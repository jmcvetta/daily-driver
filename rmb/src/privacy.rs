use std::{
    env, fs, io,
    os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt},
    path::{Component, Path},
};

fn denied() -> io::Error {
    io::Error::from(io::ErrorKind::PermissionDenied)
}

fn check_owner(meta: &fs::Metadata) -> io::Result<()> {
    if meta.uid() != rustix::process::geteuid().as_raw() || meta.mode() & 0o077 != 0 {
        return Err(denied());
    }
    Ok(())
}

/// Checks the entire directory path before creating any missing private components.
pub fn private_directory(path: &Path, create: bool) -> io::Result<()> {
    if !path.is_absolute()
        || path.components().any(|c| c == Component::ParentDir)
        || env::var_os("XDG_CACHE_HOME")
            .filter(|p| !p.is_empty())
            .is_some_and(|p| path.starts_with(p))
    {
        return Err(denied());
    }
    for dir in path.ancestors() {
        if dir.ends_with(".git")
            || dir.ends_with(".cache")
            || dir.ends_with("plugins/cache")
            || dir.ends_with(".omp/agent/git")
            || dir.ends_with(".omp/agent/npm")
        {
            return Err(denied());
        }
    }
    ensure_components(path, create)?;
    check_owner(&path.symlink_metadata()?)
}

fn ensure_components(path: &Path, create: bool) -> io::Result<()> {
    let mut dir = std::path::PathBuf::new();
    for component in path.components() {
        dir.push(component);
        match dir.symlink_metadata() {
            Ok(meta) if !meta.is_dir() => return Err(denied()),
            Ok(_) => (),
            Err(error) if error.kind() == io::ErrorKind::NotFound && create => {
                match fs::DirBuilder::new().mode(0o700).create(&dir) {
                    Ok(()) => (),
                    Err(error)
                        if error.kind() == io::ErrorKind::AlreadyExists
                            && dir.symlink_metadata()?.is_dir() =>
                    {
                        ()
                    }
                    Err(error) => return Err(error),
                }
            }
            Err(error) => return Err(error),
        }
        if dir.join(".git").try_exists()?
            || (dir.join("HEAD").try_exists()? && dir.join("objects").try_exists()?)
        {
            return Err(denied());
        }
    }
    Ok(())
}

/// Validates or exclusively creates a private regular file in a checked directory.
pub fn private_file(path: &Path, create: bool) -> io::Result<()> {
    if !path.is_absolute() {
        return Err(denied());
    }
    if create {
        match fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(path)
        {
            Ok(_) => return Ok(()),
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists => (),
            Err(error) => return Err(error),
        }
    }
    let meta = path.symlink_metadata()?;
    if !meta.is_file() || meta.nlink() != 1 {
        return Err(denied());
    }
    check_owner(&meta)
}
