import { createHash } from "node:crypto";
import { closeSync, existsSync, lstatSync, mkdirSync, openSync, realpathSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { createBlockerReader } from "./rmb-github-batch.mjs";

const unknown = Object.freeze({ known: false });
class IncompleteEvidence extends Error {}
const failedGraphQLError = error => ["RATE_LIMITED", "FORBIDDEN", "UNAUTHORIZED"].includes(error?.type);
function commitId(value) {
	if (typeof value !== "string" || !/^(?:[a-f0-9]{40}|[a-f0-9]{64})$/i.test(value)) {
		throw new Error("Invalid GitHub commit ID");
	}
	return value.toLowerCase();
}
const defaultCache = join(homedir(), ".cache", "daily-driver", "rmb-github");
const capacity = 512;

function privatePath(directory) {
	if (!process.getuid || resolve(directory) !== directory || directory.split("/").includes("plugins")) return false;
	for (let path = directory; path !== dirname(path); path = dirname(path)) {
		if (existsSync(join(path, ".git")) || path.endsWith("/.git")) return false;
	}
	mkdirSync(directory, { recursive: true, mode: 0o700 });
	const info = lstatSync(directory);
	return realpathSync(directory) === directory && info.isDirectory() &&
		info.uid === process.getuid() && !(info.mode & 0o077);
}

// A transaction stores the validator, facts and next page as a single row.
// Close between accesses: no locks or open handles span a network operation.
async function cache(directory, action) {
	if (!directory) return;
	let db;
	try {
		const Database = process.versions.bun ? (await import("bun:sqlite")).Database :
			(await import("node:sqlite")).DatabaseSync;
		if (!privatePath(directory)) return;
		const path = join(directory, "reads.sqlite");
		if (!existsSync(path)) closeSync(openSync(path, "wx", 0o600));
		const info = lstatSync(path);
		if (!info.isFile() || info.nlink !== 1 || info.uid !== process.getuid() || info.mode & 0o077) return;
		db = new Database(path);
		db.exec(`CREATE TABLE IF NOT EXISTS reads (identity TEXT UNIQUE, entry TEXT NOT NULL)`);
		return action(db);
	} catch {
		// Missing SQLite support, contention and cache loss cost only a fresh GET.
	} finally {
		db?.close();
	}
}

function remember(db, identity, entry) {
	const encoded = JSON.stringify(entry);
	if (Buffer.byteLength(encoded) > 65536) return;
	db.exec("BEGIN IMMEDIATE");
	db.prepare("INSERT OR REPLACE INTO reads VALUES (?, ?)").run(identity, encoded);
	db.prepare("DELETE FROM reads WHERE rowid <= (SELECT rowid FROM reads ORDER BY rowid DESC LIMIT 1 OFFSET ?)").run(capacity);
	db.exec("COMMIT");
}

function project(kind, value) {
	if (kind.startsWith("collection:")) {
		const field = kind.slice("collection:".length);
		if (/^[a-z_]+$/.test(field) && Number.isSafeInteger(value?.total_count) &&
			value.total_count >= 0 && Array.isArray(value[field])) {
			return { total: value.total_count, items: value[field] };
		}
		throw new Error("Incomplete GitHub collection");
	}
	switch (kind) {
		case "tip":
			return commitId(value?.commit?.sha);
		case "comments":
			if (Array.isArray(value) && value.every(item => Number.isSafeInteger(item?.id) && typeof item.updated_at === "string" &&
				/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(item.updated_at))) {
				return value.map(({ id, updated_at }) => ({ id, updated_at }));
			}
			break;
		case "comparison": {
			const base = commitId(value?.base_commit?.sha);
			const mergeBase = commitId(value?.merge_base_commit?.sha);
			if (base.length === mergeBase.length && ["ahead", "behind", "identical", "diverged"].includes(value.status)) {
				return { base, mergeBase, status: value.status };
			}
			break;
		}
		case "json":
			if (value && typeof value === "object") return value;
	}
	throw new Error("Incomplete GitHub response");
}

function nextPage(headers, url) {
	const links = headers.get("link");
	if (!links) return null;
	let next = null;
	for (const link of links.split(/,\s*(?=<)/)) {
		const match = /^<([^>]+)>;\s*rel="([^"]+)"$/.exec(link.trim());
		if (!match) throw new Error("Invalid pagination");
		if (match[2] !== "next") continue;
		const target = new URL(match[1], url);
		if (next || target.origin !== url.origin || target.pathname !== url.pathname ||
			target.username || target.password || target.hash) throw new Error("Unexpected page");
		next = target.searchParams.get("page");
		const expected = new URL(url);
		expected.searchParams.set("page", next);
		if (!/^[1-9]\d{0,8}$/.test(next) || expected.href !== target.href) throw new Error("Unexpected page filter");
	}
	return next;
}

function retryDeadline(status, headers, now) {
	const after = headers.get("retry-after");
	const reset = headers.get("x-ratelimit-remaining") === "0" && Number(headers.get("x-ratelimit-reset")) * 1000;
	const deadline = Math.max(reset || 0, after && (/^\d+$/.test(after) ?
		now + Number(after) * 1000 : Date.parse(after)) || 0);
	return deadline > now ? deadline : [429, 403].includes(status) ? now + 60000 : 0;
}

function immutable(value) {
	if (value && typeof value === "object" && !Object.isFrozen(value)) {
		for (const child of Object.values(value)) immutable(child);
		Object.freeze(value);
	}
	return value;
}

function digest(value) {
	return createHash("sha256").update(JSON.stringify(value)).digest("hex");
}

async function request(url, headers, body, timeout, signal) {
	const deadline = AbortSignal.timeout(timeout);
	const response = await fetch(url, {
		method: body ? "POST" : "GET", headers, body,
		redirect: "error", cache: "no-store", signal: signal ? AbortSignal.any([signal, deadline]) : deadline,
	});
	if (response.status !== 200) {
		await response.body?.cancel();
		return { status: response.status, headers: response.headers };
	}
	const decoder = new TextDecoder("utf-8", { fatal: true });
	let text = "", size = 0;
	for await (const chunk of response.body) {
		size += chunk.length;
		if (size > 8 * 1024 * 1024) throw new Error("Oversized GitHub response");
		text += decoder.decode(chunk, { stream: true });
	}
	try {
		return { status: 200, headers: response.headers, value: JSON.parse(text + decoder.decode()) };
	} catch {
		throw new IncompleteEvidence();
	}
}

function reusable(headers) {
	return !/\bno-store\b/i.test(headers.get("cache-control") ?? "") &&
		!headers.get("vary")?.split(",").some(name =>
			!["accept", "authorization", "x-github-api-version", "accept-encoding"].includes(name.trim().toLowerCase()));
}

function validator(value) {
	return typeof value === "string" && /^(W\/)?"[\x21\x23-\x7e]{1,256}"$/.test(value);
}

function saved(db, identity) {
	const row = db.prepare("SELECT entry FROM reads WHERE identity = ?").get(identity);
	if (!row) return;
	const { etag, facts, next, checksum } = JSON.parse(row.entry);
	if (validator(etag) && facts != null && (next === null || /^[1-9]\d{0,8}$/.test(next)) &&
		checksum === digest([identity, etag, facts, next])) return { etag, facts, next };
}

// createGitHubClient owns a session's write fences and rate deadlines. Supply
// the trusted REST root (including /api/v3 on GHES) and current access on each
// read. An unknown principal or permission scope disables all sharing.
export function createGitHubClient({ root = "https://api.github.com/", cacheDirectory = defaultCache,
	timeout = 30000, now = Date.now, maxBatchSize = 4 } = {}) {
	if (!Number.isSafeInteger(maxBatchSize) || maxBatchSize < 1 || maxBatchSize > 100) {
		throw new Error("Invalid GitHub batch size");
	}
	const api = new URL(root);
	if (!api.pathname.endsWith("/")) api.pathname += "/";
	if (api.username || api.password || api.search || api.hash ||
		(api.protocol !== "https:" && !(api.protocol === "http:" && api.hostname === "127.0.0.1"))) {
		throw new Error("Invalid GitHub endpoint");
	}
	const limits = new Map();
	// Retry metadata is not evidence. Keep failed questions separate from
	// token-wide GitHub limits so an incomplete page cannot stall other reads.
	const failures = new Map();
	let generation = 0, pending = 0;

	function beginWrite() {
		generation++;
		pending++;
		let resolved = false;
		// Call only once the outcome is known, not merely on transport return.
		return () => {
			if (resolved) return;
			resolved = true;
			pending--;
			generation++;
		};
	}

	function considerance(signal) {
		const fetchPage = (url, headers, body, timeout) => request(url, headers, body, timeout, signal);
		const reads = new Map();
		let closed = false;
		const blockers = createBlockerReader({
			api, limits, failures, maxBatchSize, now, timeout, digest, request: fetchPage, retryDeadline, immutable, failedGraphQLError,
			get generation() { return generation; },
			get pending() { return pending; },
			get closed() { return closed; },
		});

		async function read({ repository, access, path, graphql, projection = "json",
			accept = "application/vnd.github+json", version = "2022-11-28", fresh = false }) {
			if (closed || !/^[\w.-]+\/[\w.-]+$/.test(repository) || !access?.token) return unknown;
			const { token, principal, scope } = access;
			const share = [principal, scope].every(part => typeof part === "string" && part.trim());
			const auth = digest([api.href, token, principal, scope]);
			const rateKey = digest([api.href, token]);
			const headers = { authorization: `Bearer ${token}`, accept, "x-github-api-version": version };
			let body, url;
			if (graphql) {
				if (!/^\s*query\b/.test(graphql.query) || /\b(mutation|subscription)\b/.test(graphql.query) ||
					path || projection !== "json") return unknown;
				body = JSON.stringify({ query: graphql.query, operationName: graphql.operationName, variables: graphql.variables });
				headers["content-type"] = "application/json";
				url = new URL(api.pathname === "/api/v3/" ? "../graphql" : "graphql", api);
			} else {
				url = new URL(`repos/${repository}/${path}`, api);
				if (!url.href.startsWith(`${api.href}repos/${repository}/`) || url.hash || !path) return unknown;
			}
			const epoch = generation;
			const question = digest([auth, repository, body ? "POST" : "GET", url.href, body, accept, version, projection]);
			const key = `${epoch}:${question}`;
			const track = share && !pending;
			if (!fresh && track && reads.has(key)) return reads.get(key);
			const failed = failures.get(question);
			const earliest = Math.max(failed?.retryAt ?? 0, limits.get(rateKey) ?? 0);
			if (earliest > now()) return { known: false, reason: failed?.reason ?? "failed", retryAt: earliest };
			const current = () => !closed && epoch === generation && (!track || reads.get(key) === result);
			let retain = track;
			const persist = retain && !body && ["tip", "comments", "comparison"].includes(projection);

			async function page() {
				const identity = digest([auth, "GET", url.href, accept, version, projection]);
				const entry = persist && await cache(cacheDirectory, db => saved(db, identity));
				let etag = entry?.etag;
				for (let attempt = 0; attempt < 2; attempt++) {
					if (!current() || limits.get(rateKey) > now()) return;
					const response = await fetchPage(url, etag ? { ...headers, "if-none-match": etag } : headers, body, timeout);
					const { status, headers: metadata, value } = response;
					const retryAt = retryDeadline(status, metadata, now());
					if (retryAt) limits.set(rateKey, Math.max(limits.get(rateKey) ?? 0, retryAt));
					if (!current()) return;
					const tag = metadata.get("etag");
					if (!body && status === 304 && (!etag || (tag && tag !== etag))) {
						etag = undefined;
						continue;
					}
					if (status !== 200 && !(status === 304 && etag)) throw new Error("GitHub read failed");
					const allowed = reusable(metadata);
					if (!allowed || /\bno-cache\b/i.test(metadata.get("cache-control") ?? "")) retain = false;
					if (body) {
						if (value?.errors?.some(error => error.type === "RATE_LIMITED") && !retryAt) {
							limits.set(rateKey, Math.max(limits.get(rateKey) ?? 0, now() + 60000));
						}
						if (value?.errors?.some(failedGraphQLError)) {
							throw new Error("GitHub GraphQL read failed");
						}
						if (!value?.data || typeof value.data !== "object" || Array.isArray(value.data) || value.errors?.length) throw new IncompleteEvidence();
						return { facts: value.data };
					}
					let next, facts;
					try {
						next = status === 304 && !metadata.has("link") ? entry.next : nextPage(metadata, url);
						facts = status === 304 ? entry.facts : project(projection, value);
					} catch {
						throw new IncompleteEvidence();
					}
					if (persist && (status === 200 || !allowed || next !== entry.next)) {
						await cache(cacheDirectory, db => {
							if (!current()) return;
							const validatorSent = tag ?? (status === 304 ? etag : null);
							if (allowed && validator(validatorSent)) {
								remember(db, identity, { etag: validatorSent, facts, next,
									checksum: digest([identity, validatorSent, facts, next]) });
							} else db.prepare("DELETE FROM reads WHERE identity = ?").run(identity);
						});
					}
					return { facts, next };
				}
			}

			async function collect() {
				const pages = [];
				let total;
				for (let count = 0; count < 100; count++) {
					const item = await page();
					if (!item || !current()) return unknown;
					if (projection.startsWith("collection:")) {
						if (total === undefined) total = item.facts.total;
						if (total !== item.facts.total) throw new IncompleteEvidence();
						pages.push(...item.facts.items);
						if (!item.next) {
							if (pages.length !== total) throw new IncompleteEvidence();
							return immutable({ known: true, value: pages });
						}
						if (+item.next <= +(url.searchParams.get("page") ?? 1)) throw new IncompleteEvidence();
						url.searchParams.set("page", item.next);
						continue;
					}
					if (!item.next && !pages.length) return immutable({ known: true, value: item.facts });
					if (!Array.isArray(item.facts)) throw new IncompleteEvidence();
					pages.push(item.facts);
					if (!item.next) return immutable({ known: true, value: pages.flat() });
					if (+item.next <= +(url.searchParams.get("page") ?? 1)) throw new IncompleteEvidence();
					url.searchParams.set("page", item.next);
				}
				throw new IncompleteEvidence();
			}

			// Register before starting even a cacheless fetch. A fresh request
			// supersedes the prior promise, not another consumer's revision.
			const result = Promise.resolve().then(collect).catch(error => ({
				known: false, reason: error instanceof IncompleteEvidence ? "insufficient" : "failed",
			})).then(answer => {
				if (!current()) return unknown;
				if ((!retain || !answer.known) && track) reads.delete(key);
				if (answer.known) {
					failures.delete(question);
					return answer;
				}
				const time = now();
				const limit = limits.get(rateKey);
				if (limit > time) return { known: false, reason: answer.reason ?? "failed", retryAt: limit };
				const delay = Math.min((failed?.delay ?? 5000) * 2, 120000);
				const retryAt = time + delay;
				const reason = answer.reason ?? "failed";
				failures.set(question, { retryAt, delay, reason });
				return { known: false, reason, retryAt };
			});
			if (track) reads.set(key, result);
			return result;
		}
		return { read, readBlockers: blockers.read, close() { closed = true; reads.clear(); blockers.close(); } };
	}
	return { considerance, beginWrite };
}
