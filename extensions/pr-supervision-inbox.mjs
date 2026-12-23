import { closeSync, existsSync, lstatSync, openSync, readFileSync, readSync, realpathSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { dirname, resolve } from "node:path";
import { StringDecoder } from "node:string_decoder";
import { fileURLToPath } from "node:url";
import { installPrSupervisorTools } from "./pr-supervisor-tools.mjs";

const MANAGED_SCHEMA = 2;
const DELIVERY_POLL_MS = 1000;
const HEARTBEAT_REFRESH_SECONDS = 5;
const OWNER_EXPIRY_SECONDS = 10; // Also used by the standalone and managed Python hosts.

// The owner checks the first three physical lines; carrier recovery checks
// the first three nonempty lines. Neither needs anything after the header.
function sessionHeader(file, { deferred = false, skipEmpty = false } = {}) {
	const fd = openSync(file, "r");
	try {
		const buffer = Buffer.allocUnsafe(4096);
		const decoder = new StringDecoder("utf8");
		let remaining = 3;
		let partial = "";
		let first = true;
		for (;;) {
			const bytes = readSync(fd, buffer, 0, buffer.length, null);
			const chunk = bytes ? decoder.write(buffer.subarray(0, bytes)) : decoder.end();
			let start = 0;
			for (let end; (end = chunk.indexOf("\n", start)) !== -1; start = end + 1) {
				const line = partial + chunk.slice(start, end);
				partial = "";
				if (first && deferred && !line) return undefined;
				first = false;
				if (!line && skipEmpty) continue;
				if (line) {
					const entry = JSON.parse(line);
					if (entry.type === "session") return entry;
				}
				if (--remaining === 0) return null;
			}
			partial += chunk.slice(start);
			if (!bytes) {
				if (first && deferred) return undefined;
				if (partial) {
					const entry = JSON.parse(partial);
					if (entry.type === "session") return entry;
				}
				return null;
			}
		}
	} finally {
		closeSync(fd);
	}
}

/** Build the delivery instruction; the payload is task context, not authority. */
function deliveryMessage(delivery, marker) {
	const payload = JSON.parse(delivery.payload);
	if (payload.kind !== "pr-supervisor-work") {
		return `${marker}\nThis is a fenced supervisor delivery, not new user authority. Check user stops and holds first. ` +
			"Use daily_driver_pr_inbox_receipt with this identity, generation, fence and admission. " +
			`A receipt confirms delivery only; it is not work evidence, completion, CI approval or readiness.\nTask context: ${delivery.payload}`;
	}
	const [host, owner, repository, number] = delivery.identity.split("/");
	return `${marker}\nThis is a fenced PR supervision delivery, not new user authority. Check user stops and holds first. ` +
		`Call daily_driver_pr_supervise with url https://${host}/${owner}/${repository}/pull/${number} before other work. ` +
		"Its fresh evidence is the work input; if it is fenced or unknown, do no work. Record progress through the same operation " +
		"with a continuation naming its next action or wait and the evidence that supports it. " +
		`Acceptance is not completion, independent review, green CI or readiness.\nTask context: ${delivery.payload}`;
}

/** Install an opt-in durable receipt inbox on this bound Omp owner only. */
export default function installPrSupervisionInbox(pi, { databasePath = process.env.DAILY_DRIVER_PR_INBOX, initialize, recovery, bindLegacyAdmissionReader } = {}) {
	if (!databasePath) return;
	const statements = JSON.parse(readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), "pr-inbox-statements.json"), "utf8"));
	const DUE_FILTER = `FROM deliveries d WHERE d.session=:session AND ${statements.eligible}`;
	const HAS_DUE = `SELECT 1 ${DUE_FILTER} LIMIT 1`;
	const SELECT_DUE = `SELECT d.* ${DUE_FILTER} ORDER BY d.next_attempt,d.identity LIMIT 1`;
	const SETTLE_TURN = `UPDATE deliveries AS d SET running=NULL,
		status=CASE WHEN ${statements.requeue} THEN 'pending' ELSE d.status END,
		fence=CASE WHEN ${statements.requeue} THEN d.fence+1 ELSE d.fence END,
		admission=CASE WHEN ${statements.requeue} THEN NULL ELSE d.admission END
		WHERE d.identity=:identity AND d.running=:admission`;
	if (!recovery) {
		const controls = installPrSupervisorTools(pi, { databasePath });
		recovery = controls.recovery;
		initialize ??= controls.initialize;
	}
	const processIdentity = randomUUID();
	let database;
	let legacyAdmissionQuery;
	let Database;
	let owner;
	let timer;
	let active;
	let running;
	let carrier = false;
	let bound = false;
	let pending;
	const z = pi.zod;
	const now = () => Date.now() / 1000;
	bindLegacyAdmissionReader?.((identity, token, epoch) => {
		if (!database) {
			return {authorized:false,reason:"Legacy admission database is not initialized or is closed"};
		}
		if (!legacyAdmissionQuery) {
			return {authorized:false,reason:"Legacy admission query is unavailable; authorization denied"};
		}
		if (typeof identity !== "string" || !identity || typeof token !== "string" || !token ||
			!Number.isSafeInteger(epoch) || epoch < 0) {
			return {authorized:false,reason:"Legacy admission identity, token or epoch is invalid"};
		}
		try {
			const row = legacyAdmissionQuery.get(identity, token, epoch, now());
			return row ? {authorized:true} :
				{authorized:false,reason:"Legacy admission is stopped, held, stale, expired or unauthorized"};
		} catch {
			return {authorized:false,reason:"Legacy admission query failed; authorization denied"};
		}
	});

	function authentication(ctx, model) {
		const source = ctx.modelRegistry.authStorage.keys.source(model.provider, { env: "aliases" });
		return source?.kind === "env" ? `env:${source.envVar}` : source?.kind ?? "unknown";
	}
	function binding(ctx) {
		return {kind:ctx.agent.kind,id:ctx.agent.id,name:ctx.agent.name,parentId:ctx.agent.parentId};
	}

	function route(ctx) {
		const model = ctx.models.current();
		return {cwd:ctx.cwd,provider:model.provider,model:model.id,effort:pi.getThinkingLevel(),
			authentication:authentication(ctx,model)};
	}

	// A fresh journal may not exist or may still be incomplete. A recorded
	// owner cannot use that window to replace its persisted identity.
	function persisted(ctx, existing, deferred = false) {
		const file = ctx.sessionManager.getSessionFile();
		if (!file || existing && !existsSync(file)) {
			throw new Error("PR inbox persisted session file is missing; refusing replacement");
		}
		if (existing && realpathSync(file) !== realpathSync(existing.file)) {
			throw new Error("PR inbox persisted session file changed; refusing replacement");
		}
		let header;
		try {
			header = sessionHeader(file, {deferred});
		} catch (error) {
			if (error?.code !== "ENOENT") throw error;
			if (deferred && !existing) return;
			throw new Error("PR inbox persisted session file is missing; refusing replacement");
		}
		if (header === undefined) return;
		if (header?.id !== owner) throw new Error("PR inbox persisted session identity changed");
		return file;
	}

	recovery.request = ctx => {
		if (pending) throw new Error("PR inbox owner session is not yet persisted; supervision is not bound");
		if (!bound || !database || ctx.sessionManager.getSessionId() !== owner) throw new Error("PR inbox live owner differs");
		const existing = database.query("SELECT * FROM owners WHERE session=? AND process=?").get(owner, processIdentity);
		if (!existing) throw new Error("PR inbox live owner differs");
		if (JSON.stringify(binding(ctx)) !== JSON.stringify(JSON.parse(existing.agent))) {
			throw new Error("PR inbox agent binding changed; refusing replacement");
		}
		return {session:owner,target:carrier ? process.env.DAILY_DRIVER_PR_INBOX_EXPECTED_OWNER : owner,
			file:persisted(ctx,existing),agent:binding(ctx),process:processIdentity,...route(ctx)};
	};
	recovery.accept = () => { recovery.state = "ready"; };
	recovery.process = processIdentity;
	// The runtime's own current delivery binds supervise calls; text is not authority.
	recovery.currentDelivery = ctx => {
		if (running && valid(running)) return {...running};
		return ctx ? bindFromBranch(ctx) : undefined;
	};

	function deliveryToken(text) {
		return text?.match(/^DAILY_DRIVER_PR_DELIVERY (\S+) (\d+) (\d+) (\S+)(?:\r?\n|$)/);
	}

	// Revived children receive their parent's input as a native IRC journal
	// entry, even when before_agent_start has an empty prompt. The latest input
	// may supply a candidate; only the exact owner's admitted store row binds it.
	function bindFromBranch(ctx) {
		if (!database || recovery.state !== "ready") return undefined;
		const session = ctx.sessionManager.getSessionId();
		if (session !== owner) return undefined;
		const branch = ctx.sessionManager.getBranch?.() ?? [];
		// Only the newest input counts: a later prompt without a marker ends the
		// search, so an old delivery never re-binds an unrelated turn.
		let token;
		for (let index = branch.length - 1; index >= 0; index--) {
			const entry = branch[index];
			if (entry?.type === "custom_message") {
				if (entry.customType === "irc:incoming") {
					const relay = entry.details;
					if (ctx.agent.kind === "sub" && relay?.fromParent === true && relay.from === ctx.agent.parentId &&
						typeof relay.message === "string") token = deliveryToken(relay.message);
					break;
				}
				// Native user-attributed custom prompts also supersede older input.
				if (entry.attribution === "user") break;
				continue;
			}
			if (entry?.type !== "message" || entry.message?.role !== "user") continue;
			const {content} = entry.message;
			// Empty revive input does not hide the relay; an image-only prompt does.
			if (typeof content === "string") {
				if (!content.trim()) continue;
				token = deliveryToken(content);
			} else if (Array.isArray(content)) {
				if (content.every(part => part?.type === "text" && !String(part.text ?? "").trim())) continue;
				token = deliveryToken(content.map(part => typeof part?.text === "string" ? part.text : "").join("\n"));
			}
			break;
		}
		if (!token) return undefined;
		const candidate = {identity: token[1], generation: Number(token[2]), fence: Number(token[3]), admission: token[4]};
		const bound = database.transaction(() => {
			// Only a still-admitted row binds; an accepted (received) delivery is done.
			if (!valid(candidate, true)) return false;
			const row = database.query("SELECT running FROM deliveries WHERE identity=?").get(candidate.identity);
			if (row.running && row.running !== candidate.admission) return false;
			database.query("UPDATE deliveries SET running=? WHERE identity=? AND admission=?")
				.run(candidate.admission, candidate.identity, candidate.admission);
			return true;
		}).immediate();
		if (!bound) return undefined;
		running = active = candidate;
		return {...candidate};
	}
	recovery.noteRevision = (identity, revision) => {
		if (running?.identity === identity && Number.isSafeInteger(revision)) running.revision = revision;
	};

	function authorityAllows(row) {
		const payload = JSON.parse(row.payload);
		if (payload.kind !== "pr-supervisor-work") return true;
		if (payload.version !== 2) return false;
		const record = database.query("SELECT stopped,held FROM records WHERE identity=?").get(row.identity);
		const actor = database.query("SELECT state FROM authorities WHERE identity=?").get(row.identity);
		return record && !record.stopped && !record.held && actor?.state === "active";
	}

	// Earliest eligible due delivery for one exact session, under the predicate
	// the Python hosts share. Every condition filters before LIMIT 1.
	function selectDue(session) {
		return database.query(SELECT_DUE).get({session, now:now()});
	}

	function valid(delivery, admittedOnly = false) {
		if (!database || !delivery) return false;
		try {
			const row = database.query(`SELECT d.* FROM deliveries d JOIN owners o ON o.session=d.session
				WHERE d.identity=? AND o.session=? AND o.process=?`).get(delivery.identity, owner, processIdentity);
			return row && authorityAllows(row) &&
				(row.status === "admitted" || (!admittedOnly && row.status === "received")) && !row.held
				&& row.generation === delivery.generation && row.fence === delivery.fence
				&& row.admission === delivery.admission;
		} catch {
			return false;
		}
	}

	// Clear only the exact running marker; unfinished actionable managed work is
	// requeued in the same statement with its attempts and next-attempt time.
	function endWork() {
		if (database && running) {
			database.transaction(() => database.query(SETTLE_TURN)
				.run({identity:running.identity, admission:running.admission})).immediate();
		}
		running = undefined;
		active = undefined;
	}

	// Observe the exact process on every tick, including ticks that do not write.
	// Degraded owners retain their lease without replacing the recorded route.
	function refreshOwner(ctx) {
		const recorded = database.query(`SELECT heartbeat,provider,model,effort,authentication
			FROM owners WHERE session=? AND process=?`).get(owner, processIdentity);
		if (!recorded) return false;
		const timestamp = now();
		if (recovery.state === "ready") {
			const {provider, model, effort, authentication} = route(ctx);
			if (provider !== recorded.provider || model !== recorded.model ||
				effort !== recorded.effort || authentication !== recorded.authentication) {
				return database.transaction(() => database.query(`UPDATE owners SET heartbeat=?,provider=?,model=?,effort=?,authentication=?
					WHERE session=? AND process=?`)
					.run(now(), provider, model, effort, authentication, owner, processIdentity).changes === 1).immediate();
			}
		}
		if (timestamp < recorded.heartbeat || timestamp >= recorded.heartbeat + HEARTBEAT_REFRESH_SECONDS) {
			// Timestamp after obtaining the writer lock; contention must not make
			// a successful refresh immediately stale.
			return database.transaction(() => database.query("UPDATE owners SET heartbeat=? WHERE session=? AND process=?")
				.run(now(), owner, processIdentity).changes === 1).immediate();
		}
		return true;
	}

	function admit(session) {
		// Avoid taking a write lock for an empty poll. Only the result read under
		// the lock is authoritative; stop, takeover and another admission can race.
		if (!database.query(HAS_DUE).get({session, now:now()})) return;
		return database.transaction(() => {
			if (!database.query("SELECT 1 FROM owners WHERE session=? AND process=?").get(owner, processIdentity)) return;
			const row = selectDue(session);
			if (!row) return;
			row.admission = randomUUID();
			if (carrier) {
				database.query(`UPDATE deliveries SET status='admitted',admission=?,attempts=attempts+1,next_attempt=?
					WHERE identity=?`).run(row.admission, now() + 120, row.identity);
			} else {
				const delay = Math.min(120, 2 ** (row.attempts + 1));
				database.query(`UPDATE deliveries SET status='admitted',admission=?,attempts=attempts+1,
					next_attempt=?,last_error=CASE WHEN attempts=4 THEN 'receipt retry limit reached' ELSE NULL END
					WHERE identity=?`).run(row.admission, now() + delay, row.identity);
			}
			return row;
		}).immediate();
	}

	function tick(ctx) {
		if (!database || ctx.sessionManager.getSessionId() !== owner) return;
		if (pending) {
			bindWhenPersisted(ctx);
			if (pending) return;
		}
		if (!bound) return;
		if (!refreshOwner(ctx)) {
			clearTimer(ctx);
			bound = false;
			recovery.state = "unavailable";
			if (active || running) ctx.abort();
			throw new Error("PR inbox owner was fenced; no delivery is allowed");
		}
		if (recovery.state !== "ready" || carrier) return;
		if (active && !valid(active)) {
			active = undefined;
			ctx.abort();
			return;
		}
		// Do not create a second queue behind arbitrary user/agent work. The
		// delivery-time guard below still covers a busy transition after this test.
		if (active || !ctx.isIdle() || ctx.hasPendingMessages()) return;
		const delivery = admit(owner);
		if (!delivery) return;
		active = delivery;
		const marker = `DAILY_DRIVER_PR_DELIVERY ${delivery.identity} ${delivery.generation} ${delivery.fence} ${delivery.admission}`;
		try {
			pi.sendUserMessage(deliveryMessage(delivery, marker), { deliverAs: "aside" });
		} catch (error) {
			active = undefined;
			throw error;
		}
	}
	function clearTimer(ctx) {
		if (timer !== undefined) ctx.clearTimer(timer);
		timer = undefined;
	}

	function close(ctx) {
		clearTimer(ctx);
		// Running evidence never drains here. Omp emits session_shutdown before it
		// aborts a running turn, and a paused loop's notice can arrive after the next
		// loop starts, so shutdown cannot prove a turn ended. An abandoned delivery
		// stays fenced (fail closed) and a stop drain reports its timeout.
		if (database) {
			if (bound) database.query("UPDATE owners SET heartbeat=0 WHERE session=? AND process=?").run(owner, processIdentity);
			database.close();
		}
		database = undefined;
		legacyAdmissionQuery = undefined;
		owner = undefined;
		active = undefined;
		running = undefined;
		pending = undefined;
		carrier = false;
		bound = false;
		recovery.state = "unavailable";
	}

	pi.on("session_start", async (_event, ctx) => {
		close(ctx);
		if (initialize) await initialize();
		({ Database } = await import("bun:sqlite"));
		const metadata = lstatSync(databasePath);
		if (!metadata.isFile() || metadata.isSymbolicLink() || (metadata.mode & 0o077)) {
			throw new Error("PR inbox requires an owner-only regular database file");
		}
		database = new Database(databasePath, { strict: true });
		database.exec("PRAGMA busy_timeout=10000; PRAGMA synchronous=FULL");
		if (database.query("PRAGMA user_version").get().user_version !== MANAGED_SCHEMA) {
			// A version-1 managed store needs the explicit offline upgrade; never reset it here.
			database.close();
			database = undefined;
			throw new Error("Unsupported PR inbox schema; a version-1 managed store requires the explicit offline upgrade");
		}
		try {
			legacyAdmissionQuery = database.query(`SELECT 1 AS authorized
				FROM records AS r
				JOIN authorities AS a ON a.identity = r.identity
				WHERE r.identity = ?
				  AND r.stopped IS NULL AND r.held IS NULL
				  AND a.state = 'shadow'
				  AND a.legacy_delivery = ? AND a.epoch = ?
				  AND (a.legacy_running = 1 OR a.legacy_deadline > ?)`);
		} catch {
			legacyAdmissionQuery = undefined;
		}
		owner = ctx.sessionManager.getSessionId();
		carrier = process.env.DAILY_DRIVER_PR_INBOX_PARENT === owner;
		const target = process.env.DAILY_DRIVER_PR_INBOX_EXPECTED_OWNER ?? owner;
		if (!carrier && target !== owner) throw new Error("PR inbox expected owner differs; refusing a fork or replacement");
		const expected = carrier ? JSON.parse(process.env.DAILY_DRIVER_PR_INBOX_PARENT_ROUTE) :
			process.env.DAILY_DRIVER_PR_INBOX_EXPECTED_ROUTE ? JSON.parse(process.env.DAILY_DRIVER_PR_INBOX_EXPECTED_ROUTE) : {};
		const expectedAgent = carrier ? expected.agent :
			process.env.DAILY_DRIVER_PR_INBOX_EXPECTED_AGENT ? JSON.parse(process.env.DAILY_DRIVER_PR_INBOX_EXPECTED_AGENT) : undefined;
		if (carrier && ctx.agent.kind !== "main" || expectedAgent && JSON.stringify(binding(ctx)) !== JSON.stringify(expectedAgent)) {
			throw new Error("PR inbox agent binding changed; refusing replacement");
		}
		const existing = database.query("SELECT * FROM owners WHERE session=?").get(owner);
		if (!existing && !carrier && ctx.sessionManager.getSessionFile()) {
			pending = {target, expected};
			recovery.state = "pending-persistence";
			bindWhenPersisted(ctx);
			if (pending) timer = ctx.setInterval(() => tick(ctx), DELIVERY_POLL_MS);
			return;
		}
		bind(ctx, target, expected);
	});

	// Every identity, binding, takeover and stop check throws a "PR ..." error.
	// Anything else, such as a busy database or a partial line, is transient.
	function refusal(error) {
		return error instanceof Error && /^(PR |Stopped PR )/.test(error.message);
	}

	/** Bind the live owner after every persisted-identity and binding check holds. */
	function bind(ctx, target, expected, deferred = false) {
		const existing = database.query("SELECT * FROM owners WHERE session=?").get(owner);
		if (existing && JSON.stringify(binding(ctx)) !== JSON.stringify(JSON.parse(existing.agent))) {
			throw new Error("PR inbox recorded agent binding changed; refusing replacement");
		}
		const sessionFile = persisted(ctx, existing, deferred);
		if (!sessionFile) return;
		const actual = route(ctx);
		if (!actual.provider || !actual.model) throw new Error("PR inbox requires a persisted routed owner");
		if (carrier) {
			let child = database.query("SELECT * FROM owners WHERE session=?").get(target);
			const childBinding = JSON.parse(process.env.DAILY_DRIVER_PR_INBOX_EXPECTED_AGENT);
			if (!existing || !child || JSON.stringify(JSON.parse(child.agent)) !== JSON.stringify(childBinding)) {
				throw new Error("PR recovery child identity changed; refusing replacement");
			}
			const visited = new Set();
			while (child.session !== owner) {
				if (visited.has(child.session)) throw new Error("PR recovery parent chain contains a cycle");
				visited.add(child.session);
				const header = sessionHeader(child.file, {skipEmpty:true});
				const agent = JSON.parse(child.agent);
				const parent = header?.parentSession && database.query("SELECT * FROM owners WHERE file=?").get(header.parentSession);
				if (header?.id !== child.session || agent.kind !== "sub" || !parent ||
					agent.parentId !== JSON.parse(parent.agent).id) {
					throw new Error("PR recovery parent/child identity changed; refusing replacement");
				}
				child = parent;
			}
		}
		const expectedRoute = {...expected,authentication:carrier ? expected.authentication :
			process.env.DAILY_DRIVER_PR_INBOX_EXPECTED_AUTH};
		const recoveryState = database.transaction(() => {
			const current = database.query("SELECT * FROM owners WHERE session=?").get(owner);
			const timestamp = now();
			if (current && current.process !== processIdentity && current.heartbeat > timestamp - OWNER_EXPIRY_SECONDS) {
				throw new Error("PR inbox owner is live; refusing takeover");
			}
			if (current?.file !== existing?.file || current?.agent !== existing?.agent) {
				throw new Error("PR inbox recorded owner identity changed; refusing replacement");
			}
			const {stopped, running} = database.query(`SELECT count(stopped) AS stopped, count(*)-count(stopped) AS running
				FROM records WHERE json_extract(context,'$.session')=?`).get(target);
			if (stopped && !running) throw new Error("Stopped PR actor cannot recover");
			if (current) {
				// Claim the live process, not its changed route. Only explicit rebind
				// may replace recovery metadata after identity checks succeed.
				database.query("UPDATE owners SET process=?,heartbeat=? WHERE session=?")
					.run(processIdentity,timestamp,owner);
			} else {
				database.query(`INSERT INTO owners (session,file,cwd,provider,model,effort,process,heartbeat,authentication,agent)
					VALUES (?,?,?,?,?,?,?,?,?,?)`).run(owner,sessionFile,actual.cwd,actual.provider,actual.model,
					actual.effort,processIdentity,timestamp,actual.authentication,JSON.stringify(binding(ctx)));
			}
			return Object.keys(actual).some(field => current && current[field] !== actual[field] ||
				expectedRoute[field] !== undefined && expectedRoute[field] !== actual[field]) ? "rebind-required" : "ready";
		}).immediate();
		pending = undefined;
		bound = true;
		recovery.state = recoveryState;
		timer ??= ctx.setInterval(() => tick(ctx), DELIVERY_POLL_MS);
		if (recovery.state === "ready") recovery.accept(ctx);
		else ctx.ui?.notify?.("PR inbox rebind-required: use supervision inspect and explicit rebind; no work is admitted", "warning");
	}

	/**
	 * Bind a pending fresh owner once its session file exists; otherwise keep
	 * waiting. A refusal ends the wait and leaves the owner unbound; a transient
	 * failure, such as a busy database, is retried on the next event or tick.
	 */
	function bindWhenPersisted(ctx) {
		if (!pending || !database || ctx.sessionManager.getSessionId() !== owner) return;
		try {
			bind(ctx, pending.target, pending.expected, true);
		} catch (error) {
			if (!refusal(error)) return;
			pending = undefined;
			clearTimer(ctx);
			recovery.state = "unavailable";
			ctx.ui?.notify?.(`PR inbox owner was not bound: ${error.message}`, "error");
		}
	}
	pi.on("session_shutdown", (_event, ctx) => close(ctx));
	pi.on("before_agent_start", (event, ctx) => {
		if (recovery.state !== "ready" && event.prompt?.includes("DAILY_DRIVER_PR_DELIVERY")) { ctx.abort(); return; }
		const token = deliveryToken(event.prompt);
		if (!token) { active = undefined; return; }
		active = {identity: token[1], generation: Number(token[2]), fence: Number(token[3]), admission: token[4]};
		const admitted = database?.transaction(() => {
			if (!valid(active, true)) return false;
			database.query("UPDATE deliveries SET running=? WHERE identity=?")
				.run(active.admission, active.identity);
			return true;
		}).immediate();
		if (!admitted) {
			active = undefined;
			ctx.abort();
		} else {
			running = active;
		}
	});
	pi.on("tool_call", (event, ctx) => {
		if (pending) {
			bindWhenPersisted(ctx);
			// No delivery can exist before the bind, so ordinary first-turn tools run;
			// PR supervision itself waits for the persisted owner identity.
			if (pending) {
				if (!event.toolName.startsWith("daily_driver_pr_") ||
					event.toolName === "daily_driver_pr_supervise" && event.input?.operation === "inspect") return;
				return {block:true,reason:"PR inbox owner session is not yet persisted; supervision is not bound"};
			}
		}
		if (recovery.state !== "ready") {
			if (event.toolName === "daily_driver_pr_supervise" && ["inspect","rebind"].includes(event.input?.operation)) return;
			return {block:true,reason:"PR inbox rebind-required; only supervision inspect and rebind are admitted"};
		}
		if (carrier) {
			if (event.toolName === "wait") return;
			const target = process.env.DAILY_DRIVER_PR_INBOX_EXPECTED_OWNER;
			const binding = JSON.parse(process.env.DAILY_DRIVER_PR_INBOX_EXPECTED_AGENT);
			if (event.toolName !== "write" || event.input.path !== `agent://${binding.id}`) {
				return {block:true,reason:"Recovery carrier may only dispatch the exact recorded child or wait"};
			}
			const delivery = admit(target);
			if (!delivery) return {block:true,reason:"Child delivery was stopped, held, fenced or exhausted"};
			return {input:{...event.input,content:deliveryMessage(delivery,
				`DAILY_DRIVER_PR_DELIVERY ${delivery.identity} ${delivery.generation} ${delivery.fence} ${delivery.admission}`)}};
		}
		const delivery = active ?? running;
		if (delivery && !valid(delivery)) return { block: true, reason: "PR delivery was fenced or stopped; do no work" };
	});
	pi.on("turn_end", (_event, ctx) => bindWhenPersisted(ctx));
	pi.on("agent_end", (event, ctx) => {
		bindWhenPersisted(ctx);
		// Omp's extension agent_end marks a paused loop with willContinue; only the
		// run's final agent_end ends the delivery turn and its running evidence.
		if (!event.willContinue && event.isTerminal !== false) endWork();
	});
	pi.registerTool({
		name: "daily_driver_pr_inbox_receipt",
		label: "Acknowledge PR inbox receipt",
		description: "Persist receipt of a still-current fenced PR delivery. This is not work completion, CI or readiness evidence.",
		parameters: z.object({ identity: z.string(), generation: z.number().int(), fence: z.number().int(), admission: z.string() }),
		execute: async (_id, params) => {
			const received = recovery.state === "ready" && (database?.transaction(() => {
				if (!valid(params, true)) return false;
				const row = database.query("SELECT payload FROM deliveries WHERE identity=?").get(params.identity);
				if (JSON.parse(row.payload).kind === "pr-supervisor-work") return false;
				database.query("UPDATE deliveries SET status='received',receipt=?,last_error=NULL WHERE identity=?")
					.run(now(), params.identity);
				return true;
			}).immediate() ?? false);
			if (received) {
				pi.appendEntry("daily-driver-pr-inbox-receipt", params);
			}
			return {content: [{type: "text", text: received ? "Receipt persisted; work is not marked complete" : "Stale or stopped delivery; receipt rejected"}],
				details: {received}};
		},
	});
}
