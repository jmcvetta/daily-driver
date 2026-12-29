/** Parse an exact GitHub PR URL into its normalized identity without contacting GitHub. */
export function pullRequestIdentity(url) {
	const match = typeof url === "string" && /^https:\/\/([A-Za-z0-9.-]+)\/([A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+)\/pull\/([1-9][0-9]*)\/?$/.exec(url.trim());
	if (!match) throw new Error("An exact GitHub PR URL is required");
	const [, host, repository, numberText] = match;
	return { host, repository, number: Number(numberText),
		identity: `${host.toLowerCase()}/${repository.toLowerCase()}/${Number(numberText)}` };
}
