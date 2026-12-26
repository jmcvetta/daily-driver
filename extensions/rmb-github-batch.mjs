// createBlockerReader batches independent blocker connections within one Considerance.
export function createBlockerReader(state) {
	const { api, limits, maxBatchSize, now, timeout, digest, request, retryDeadline, immutable } = state;
	const blockerReads = new Map();
	const batches = new Map();
	const unknown = Object.freeze({ known: false, reason: "insufficient" });
	const failed = Object.freeze({ known: false, reason: "failed" });
		// Blocker questions due in the same turn share a bounded GraphQL query.
		// A fresh question or a pending write never joins an earlier request.
		function readBlockers({ repository, access, number, fresh = false }) {
			if (state.closed || !/^[\w.-]+\/[\w.-]+$/.test(repository) || !access?.token ||
				!Number.isSafeInteger(number) || number < 1 || number > 2147483647) return Promise.resolve(unknown);
			const { token, principal, scope } = access;
			const share = [principal, scope].every(part => typeof part === "string" && part.trim());
			const epoch = state.generation;
			const auth = digest([api.href, token, principal, scope]);
			const rateKey = digest([api.href, token]);
			const key = digest([epoch, auth, repository, number]);
			const track = share && !state.pending && !fresh;
			if (fresh) blockerReads.delete(key);
			if (track && blockerReads.has(key)) return blockerReads.get(key);
			const earliest = limits.get(rateKey) ?? 0;
			if (earliest > now()) return Promise.resolve({ known: false, reason: "failed", retryAt: earliest });
			let resolveAnswer;
			const result = new Promise(resolve => { resolveAnswer = resolve; });
			if (track) blockerReads.set(key, result);
			const item = { repository, number, token, rateKey, epoch, key, track, resolve: resolveAnswer,
				cursor: null, total: null, nodes: [], seen: new Set(), cursors: new Set() };
			const group = track ? `${epoch}:${auth}` : Symbol();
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
			await Promise.all(Array.from({ length: Math.ceil(items.length / maxBatchSize) }, (_, index) =>
				fetchBlockers(items.slice(index * maxBatchSize, (index + 1) * maxBatchSize))));
		}

		async function fetchBlockers(items) {
			const finish = (item, answer) => {
				if (state.closed || item.epoch !== state.generation) answer = unknown;
				if (!answer.known && item.track) blockerReads.delete(item.key);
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
						selections.push(`s${index}: repository(owner: $owner${index}, name: $name${index}) { issue(number: $number${index}) { blockedBy(first: 25, after: $after${index}) { totalCount pageInfo { hasNextPage endCursor } nodes { id number state repository { nameWithOwner } } } } }`);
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
					if (value?.errors?.some(error => error.type === "RATE_LIMITED") && !retryAt) {
						limits.set(remaining[0].rateKey, now() + 60000);
					}
					if (!value?.data || typeof value.data !== "object" ||
						Array.isArray(value.data) || (value.errors && !Array.isArray(value.errors)) ||
						value.errors?.some(error => !Array.isArray(error.path) ||
							!/^s(?:0|[1-9]\d*)$/.test(error.path[0]) || Number(error.path[0].slice(1)) >= remaining.length)) break;
					if (/\b(?:no-store|no-cache)\b/i.test(response.headers.get("cache-control") ?? "") ||
						response.headers.get("vary")?.split(",").some(name =>
							!["accept", "authorization", "x-github-api-version", "accept-encoding"].includes(name.trim().toLowerCase()))) {
						for (const item of remaining) if (item.track) blockerReads.delete(item.key);
					}
					const next = [];
					for (const [index, item] of remaining.entries()) {
						const alias = `s${index}`;
						try {
							const error = value.errors?.find(error => error.path[0] === alias);
							if (error?.type === "RATE_LIMITED") {
								finish(item, { ...failed, retryAt: limits.get(item.rateKey) });
								continue;
							}
							if (error) throw new Error("Incomplete subject");
							const connection = value.data[alias]?.issue?.blockedBy;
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
	return { read: readBlockers, close() { blockerReads.clear(); } };
}
