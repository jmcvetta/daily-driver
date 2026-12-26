const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const KEY = new RegExp(`^(embark|pr|review-cycle):([^/]+)/([^/]+)/([^/#]+)#([1-9][0-9]*)(:run:${UUID})?$`, "iu");

/** Match a complete watch registration or opaque work identifier. */
export const REGISTRATION_ID = new RegExp(`^${UUID}$`, "iu");

/** Validate a workflow subject and normalize its repository and optional run. */
export function canonicalKey(value, label = "key", requireRun = false) {
	if (typeof value !== "string" || !value.trim()) throw new Error(`${label} must be nonblank text`);
	const match = KEY.exec(value);
	if (!match) throw new Error(`${label} must identify workflow:host/owner/repository#number, optionally with :run:<uuid>`);
	const [, workflow, host, owner, repository, number, run = ""] = match;
	if (requireRun && !run) throw new Error("Obligations require a run UUID");
	if (!Number.isSafeInteger(Number(number))) throw new Error(`${label} number must be a positive integer`);
	if (!/^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::[0-9]+)?$/iu.test(host) ||
		![owner, repository].every(part => /^[a-z0-9_.-]+$/iu.test(part) && part !== "." && part !== "..")) {
		throw new Error(`${label} has an invalid host or repository`);
	}
	return value.toLowerCase();
}
