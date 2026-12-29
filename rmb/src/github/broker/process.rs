use super::super::Gap;
use rustix::{
    event::{PollFd, PollFlags, Timespec, poll},
    fs::{OFlags, fcntl_getfl, fcntl_setfl},
    process::{Pid, Signal, getpgrp, getpid, getppid, kill_process_group},
};
use std::{
    env,
    io::{self, Read, Write},
    os::{fd::AsFd, unix::process::CommandExt},
    process::{Child, Command, ExitStatus, Stdio},
    time::{Duration, Instant},
};

const MAX_OUTPUT: usize = super::MAX_BODY + super::MAX_HEADERS;

pub(in crate::github) struct Capture {
    pub bytes: Vec<u8>,
    pub status: Result<ExitStatus, Gap>,
    pub input_complete: bool,
}

pub(super) fn capture(
    command: &mut Command,
    mut input: &[u8],
    timeout: Duration,
) -> Result<Capture, Gap> {
    let deadline = Instant::now() + timeout;
    let group = isolate(command);
    let mut child = command
        .stdin(if input.is_empty() {
            Stdio::null()
        } else {
            Stdio::piped()
        })
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(spawn_error)?;
    let mut bytes = Vec::new();
    let status = exchange(&mut child, &mut input, &mut bytes, deadline);
    if status.is_err() {
        if group {
            if let Some(pid) = Pid::from_raw(child.id() as i32) {
                let _ = kill_process_group(pid, Signal::KILL);
            }
        } else {
            let _ = child.kill();
        }
        let _ = child.wait();
    }
    Ok(Capture {
        bytes,
        status,
        input_complete: input.is_empty(),
    })
}

fn spawn_error(error: io::Error) -> Gap {
    match error.kind() {
        io::ErrorKind::NotFound | io::ErrorKind::PermissionDenied => Gap::Http(401),
        _ => Gap::Transport,
    }
}

fn isolate(command: &mut Command) -> bool {
    let omp = env::var("RMB_OMP_PID").ok().and_then(|p| p.parse().ok());
    let supervised =
        omp.is_some() && getppid().map(Pid::as_raw_pid) == omp && getpid() == getpgrp();
    // Omp owns its exchange group and kills it on abort. Standalone rmb
    // gives the broker its own group so a timed-out wrapper can be killed too.
    if !supervised {
        command.process_group(0);
    }
    #[cfg(target_os = "linux")]
    {
        let parent = getpid();
        // SAFETY: the fork hook uses only prctl/getppid and plain errno conversion.
        unsafe {
            command.pre_exec(move || {
                rustix::process::set_parent_process_death_signal(Some(Signal::KILL))?;
                if getppid() != Some(parent) {
                    return Err(io::Error::from(io::ErrorKind::Interrupted));
                }
                Ok(())
            });
        }
    }
    !supervised
}

fn nonblocking(fd: &impl AsFd) -> Result<(), Gap> {
    let flags = fcntl_getfl(fd).map_err(|_| Gap::Transport)?;
    fcntl_setfl(fd, flags | OFlags::NONBLOCK).map_err(|_| Gap::Transport)
}

fn exchange(
    child: &mut Child,
    input: &mut &[u8],
    bytes: &mut Vec<u8>,
    deadline: Instant,
) -> Result<ExitStatus, Gap> {
    let mut stdin = child.stdin.take();
    let mut stdout = child.stdout.take();
    if let Some(pipe) = &stdin {
        nonblocking(pipe)?;
    }
    nonblocking(stdout.as_ref().ok_or(Gap::Transport)?)?;
    while stdin.is_some() || stdout.is_some() {
        wait_pipes(stdin.as_ref(), stdout.as_ref(), remaining(deadline)?)?;
        if let Some(pipe) = &mut stdin
            && write_input(pipe, input)?
        {
            stdin = None;
        }
        if let Some(pipe) = &mut stdout
            && read_output(pipe, bytes)?
        {
            stdout = None;
        }
    }
    // EOF alone is not process completion. A wrapper can close its stdout
    // before it exits; keep this wait within the same deadline.
    loop {
        if let Some(status) = child.try_wait().map_err(|_| Gap::Transport)? {
            return Ok(status);
        }
        std::thread::sleep(remaining(deadline)?.min(Duration::from_millis(5)));
    }
}

fn remaining(deadline: Instant) -> Result<Duration, Gap> {
    let delay = deadline.saturating_duration_since(Instant::now());
    (!delay.is_zero()).then_some(delay).ok_or(Gap::Http(408))
}

fn wait_pipes(
    input: Option<&impl AsFd>,
    output: Option<&impl AsFd>,
    delay: Duration,
) -> Result<(), Gap> {
    let out = output.map(|fd| PollFd::new(fd, PollFlags::IN));
    let inp = input.map(|fd| PollFd::new(fd, PollFlags::OUT));
    let timeout = Timespec {
        tv_sec: delay.as_secs() as _,
        tv_nsec: delay.subsec_nanos().into(),
    };
    let result = match (inp, out) {
        (Some(inp), Some(out)) => poll(&mut [inp, out], Some(&timeout)),
        (Some(pipe), None) | (None, Some(pipe)) => poll(&mut [pipe], Some(&timeout)),
        (None, None) => return Ok(()),
    };
    match result {
        Ok(_) | Err(rustix::io::Errno::INTR) => Ok(()),
        Err(_) => Err(Gap::Transport),
    }
}

fn write_input(pipe: &mut impl Write, input: &mut &[u8]) -> Result<bool, Gap> {
    match pipe.write(input) {
        Ok(0) => Err(Gap::Incomplete),
        Ok(count) => {
            *input = &input[count..];
            Ok(input.is_empty())
        }
        // An authentication or transport failure may close stdin early. Keep
        // reading stdout to recover its status and retry headers, but record
        // the incomplete submission if the process claims success.
        Err(e) if e.kind() == io::ErrorKind::BrokenPipe => Ok(true),
        Err(e)
            if e.kind() == io::ErrorKind::WouldBlock || e.kind() == io::ErrorKind::Interrupted =>
        {
            Ok(false)
        }
        Err(_) => Err(Gap::Transport),
    }
}

fn read_output(pipe: &mut impl Read, bytes: &mut Vec<u8>) -> Result<bool, Gap> {
    let mut buffer = [0; 16 * 1024];
    match pipe.read(&mut buffer) {
        Ok(0) => Ok(true),
        Ok(count) if count <= MAX_OUTPUT - bytes.len() => {
            bytes.extend_from_slice(&buffer[..count]);
            Ok(false)
        }
        Ok(_) => Err(Gap::Incomplete),
        Err(e)
            if e.kind() == io::ErrorKind::WouldBlock || e.kind() == io::ErrorKind::Interrupted =>
        {
            Ok(false)
        }
        Err(_) => Err(Gap::Transport),
    }
}
