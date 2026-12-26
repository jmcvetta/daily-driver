// createBlockerReader batches independent blocker connections within one Considerance.
export function createBlockerReader(state) {
	const { api, limits, failures, maxBatchSize, now, timeout, digest, request, retryDeadline, immutable, failedGraphQLError } = state;
	const blockerReads = new Map();
	const latest = new Map();
	const batches = new Map();
	const unknown = Object.freeze({ known: false, reason: "insufficient" });
	const failed = Object.freeze({ known: false, reason: "failed" });
		// Blocker questions due in the same turn share a bounded GraphQL query.
		// A fresh question or a pending write never joins an earlier request.
		function readBlockers({ repository, access, number, fresh = false }) {
			if (state.closed || !/^[\w.-]+\/[\w.-]+$/.test(repository) || !access?.token ||
				!Number.isSafeInteger(number) || number < 1 || number > 2147483647) return Promise.resolve(unknown);
			repository = repository.toLowerCase();
			const { token, principal, scope } = access;
			const share = [principal, scope].every(part => typeof part === "string" && part.trim());
			const epoch = state.generation;
			const auth = digest([api.href, token, principal, scope]);
			const rateKey = digest([api.href, token]);
			const question = digest(["blockers", auth, repository, number]);
			const key = `${epoch}:${question}`;
			const track = share && !state.pending;
			if (!fresh && track && blockerReads.has(key)) return blockerReads.get(key);
			const prior = failures.get(question);
			const earliest = Math.max(limits.get(rateKey) ?? 0, prior?.retryAt ?? 0);
			if (earliest > now()) return Promise.resolve({ known: false, reason: prior?.reason ?? "failed", retryAt: earliest });
			let resolveAnswer;
			const result = new Promise(resolve => { resolveAnswer = resolve; });
			if (track) {
				blockerReads.set(key, result);
				latest.set(key, result);
			}
			const item = { repository, number, token, rateKey, epoch, key, question, track, result, resolve: resolveAnswer,
				cursor: null, total: null, subject: null, retain: true, nodes: [], seen: new Set(), cursors: new Set() };
			const group = track && !fresh ? `${epoch}:${auth}` : Symbol();
			if (!batches.has(group)) {
				batches.set(group, []);
				queueMicrotask(() => flush(group));
			}
			batches.get(group).push(item);
			return result;
		}

		async function flush(group) {
			const items = batches.get(group);
			batches.delete(group);
			if (!items) return;
			for (let index = 0; index < items.length; index += maxBatchSize) {
				await fetchBlockers(items.slice(index, index + maxBatchSize));
			}
		}

		async function fetchBlockers(items) {
			const finish = (item, answer) => {
				if (state.closed || item.epoch !== state.generation ||
					(item.track && latest.get(item.key) !== item.result)) {
					item.resolve(unknown);
					return;
				}
				if (answer.known) {
					failures.delete(item.question);
				} else {
					if (item.track && blockerReads.get(item.key) === item.result) blockerReads.delete(item.key);
					const prior = failures.get(item.question);
					const delay = Math.min((prior?.delay ?? 5000) * 2, 120000);
					const retryAt = Math.max(answer.retryAt ?? 0, now() + delay);
					failures.set(item.question, { retryAt, delay, reason: answer.reason });
					answer = { ...answer, retryAt };
				}
				item.resolve(answer);
			};
			let remaining = items;
			try {
				for (let page = 0; page < 100 && remaining.length; page++) {
					if (state.closed || remaining.some(item => item.epoch !== state.generation)) break;
					const deadline = limits.get(remaining[0].rateKey);
					if (deadline > now()) {
						for (const item of remaining) finish(item, { known: false, reason: "failed", retryAt: deadline });
						return;
					}
					const variables = {};
					const declarations = [], selections = [];
					for (const [index, item] of remaining.entries()) {
						const [owner, name] = item.repository.split("/");
						Object.assign(variables, { [`owner${index}`]: owner, [`name${index}`]: name,
							[`number${index}`]: item.number, [`after${index}`]: item.cursor });
						declarations.push(`$owner${index}: String!, $name${index}: String!, $number${index}: Int!, $after${index}: String`);
						selections.push(`s${index}: repository(owner: $owner${index}, name: $name${index}) { issue(number: $number${index}) { id number updatedAt repository { nameWithOwner } blockedBy(first: 25, after: $after${index}) { totalCount pageInfo { hasNextPage endCursor } nodes { id number state repository { nameWithOwner } } } } }`);
					}
					const body = JSON.stringify({ query: `query Blockers(${declarations.join(", ")}) { ${selections.join(" ")} }`,
						operationName: "Blockers", variables });
					const url = new URL(api.pathname === "/api/v3/" ? "../graphql" : "graphql", api);
					const response = await request(url, { authorization: `Bearer ${remaining[0].token}`,
						accept: "application/vnd.github+json", "x-github-api-version": "2022-11-28",
						"content-type": "application/json" }, body, timeout);
					const retryAt = retryDeadline(response.status, response.headers, now());
					if (retryAt) limits.set(remaining[0].rateKey, Math.max(limits.get(remaining[0].rateKey) ?? 0, retryAt));
					if (response.status !== 200) {
						for (const item of remaining) finish(item, retryAt ? { ...failed, retryAt } : failed);
						return;
					}
					const value = response.value;
					if (value?.errors && !Array.isArray(value.errors)) break;
					const errors = value?.errors ?? [];
					if (errors.some(error => error?.type === "RATE_LIMITED") && !retryAt) {
						limits.set(remaining[0].rateKey, now() + 60000);
					}
					const globalErrors = errors.filter(error => !Array.isArray(error.path) || !error.path.length);
					if (globalErrors.length) {
						if (globalErrors.some(failedGraphQLError)) {
							for (const item of remaining) finish(item, { ...failed, retryAt: limits.get(item.rateKey) });
							return;
						}
						break;
					}
					if (errors.some(error => !/^s(?:0|[1-9]\d*)$/.test(error.path[0]) ||
						Number(error.path[0].slice(1)) >= remaining.length)) break;
					if (!value?.data || typeof value.data !== "object" || Array.isArray(value.data)) {
						for (const [index, item] of remaining.entries()) {
							const denied = errors.some(error => error.path[0] === `s${index}` && failedGraphQLError(error));
							finish(item, denied ? { ...failed, retryAt: limits.get(item.rateKey) } : unknown);
						}
						return;
					}
					const seenSubjects = new Set();
					let ambiguous = false;
					for (const [index, item] of remaining.entries()) {
						if (value.errors?.some(error => error.path[0] === `s${index}`)) continue;
						const subject = value.data[`s${index}`]?.issue;
						const repository = subject?.repository?.nameWithOwner;
						if (typeof subject?.id !== "string" || !subject.id || seenSubjects.has(subject.id) ||
							subject.number !== item.number || typeof repository !== "string" ||
							repository.toLowerCase() !== item.repository.toLowerCase() ||
							typeof subject.updatedAt !== "string" ||
							!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(subject.updatedAt)) {
							ambiguous = true;
							break;
						}
						seenSubjects.add(subject.id);
					}
					if (ambiguous) break;
					const retain = !/\b(?:no-store|no-cache)\b/i.test(response.headers.get("cache-control") ?? "") &&
						!response.headers.get("vary")?.split(",").some(name =>
							!["accept", "authorization", "x-github-api-version", "accept-encoding"].includes(name.trim().toLowerCase()));
					const next = [];
					for (const [index, item] of remaining.entries()) {
						const alias = `s${index}`;
						item.retain &&= retain;
						if (!item.retain && item.track && blockerReads.get(item.key) === item.result) {
							blockerReads.delete(item.key);
						}
						try {
							const error = errors.find(error => error.path[0] === alias && failedGraphQLError(error)) ??
								errors.find(error => error.path[0] === alias);
							if (failedGraphQLError(error)) {
								finish(item, { ...failed, retryAt: limits.get(item.rateKey) });
								continue;
							}
							if (error) throw new Error("Incomplete subject");
							const subject = value.data[alias].issue;
							const stamp = `${subject.id}:${subject.updatedAt}`;
							if (item.subject !== null && item.subject !== stamp) throw new Error("Changed subject");
							item.subject = stamp;
							const connection = subject.blockedBy;
							const { totalCount, pageInfo, nodes } = connection ?? {};
							if (!Number.isSafeInteger(totalCount) || totalCount < 0 || totalCount > 250 ||
								(item.total !== null && item.total !== totalCount) || !Array.isArray(nodes) ||
								typeof pageInfo?.hasNextPage !== "boolean") throw new Error("Invalid connection");
							item.total = totalCount;
							for (const node of nodes) {
								const repo = node?.repository?.nameWithOwner;
								if (typeof node?.id !== "string" || !node.id || item.seen.has(node.id) ||
									!Number.isSafeInteger(node.number) || node.number < 1 ||
									!["OPEN", "CLOSED"].includes(node.state) ||
									typeof repo !== "string" || !/^[\w.-]+\/[\w.-]+$/.test(repo)) throw new Error("Invalid blocker");
								item.seen.add(node.id);
								item.nodes.push({ repository: repo, number: node.number, state: node.state, id: node.id });
							}
							if (item.nodes.length > totalCount) throw new Error("Invalid count");
							if (pageInfo.hasNextPage) {
								const cursor = pageInfo.endCursor;
								if (typeof cursor !== "string" || !cursor || item.cursors.has(cursor) ||
									item.nodes.length >= totalCount) throw new Error("Invalid cursor");
								item.cursors.add(cursor);
								item.cursor = cursor;
								next.push(item);
							} else {
								if (item.nodes.length !== totalCount) throw new Error("Missing page");
								finish(item, immutable({ known: true, value: item.nodes }));
							}
						} catch {
							finish(item, unknown);
						}
					}
					remaining = next;
				}
			} catch {
				for (const item of remaining) finish(item, failed);
				return;
			}
			for (const item of remaining) finish(item, unknown);
		}
	return { read: readBlockers, close() { blockerReads.clear(); latest.clear(); } };
}
