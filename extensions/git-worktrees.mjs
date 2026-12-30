/** Parse `git worktree list --porcelain -z` into ordered worktree records. */
export function parseWorktreeRecords(listing) {
	const records = [];
	let record = null;
	for (const field of listing?.split("\0") ?? []) {
		if (field.startsWith("worktree ")) {
			if (record) records.push(record);
			record = { root: field.slice("worktree ".length), branch: "" };
		} else if (record && field.startsWith("branch ")) {
			record.branch = field.slice("branch ".length);
		}
	}
	if (record) records.push(record);
	return records;
}
