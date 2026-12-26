import { createHash } from "node:crypto";

const digest = value => createHash("sha256").update(JSON.stringify(value)).digest("hex");

function gap(answer, now) {
	const incomplete = answer.status === "insufficient";
	return { coverage: incomplete ? "incomplete" : "failed", failure: incomplete ? "incomplete" : "unavailable",
		observedAt: now(), deadline: answer.retryAt, invalidateDependents: answer.moved };
}

function feedbackFacts(facts) {
	return { digest: digest(facts), reviews: facts.reviews.length, comments: facts.comments.length,
		replies: facts.replies.length, unresolved: facts.threads.filter(item => !item.isResolved).length,
		requested: facts.requestedReviewers.length + facts.requestedTeams.length };
}

/** Examine current PR facts and decide separately for each due responsibility. Never authorize a write. */
export function prActions({ examinations, now, active }) {
	const moved = () => gap({ status: "insufficient", moved: true }, now);
	async function examine(record) {
		const { key, scope, responsibility, lastSuccess } = record;
		if (!["currency", "ci", "review", "landing"].includes(scope) ||
			key.startsWith("review-cycle:") && !["ci", "review"].includes(responsibility)) {
			return gap({ status: "insufficient" }, now);
		}
		const [, repository, number] = /^[^/]+\/([^#]+)#(\d+):run:/u.exec(key);
		const subject = { repository, number: Number(number) };
		const ask = variant => examinations.examine({ variant, subject });
		const status = await ask("pr-status");
		if (status.status !== "success") return gap(status, now);
		const { state, draft, head, target, source } = status.facts;
		const material = { state, draft };
		if (state !== "open") return { coverage: "covered", observedAt: status.observedAt, revision: { head }, material,
			siblings: active.filter(item => item.key === key && item.responsibility !== responsibility)
				.map(item => ({ responsibility: item.responsibility, revision: item.revision })) };
		const currency = await ask("branch-currency");
		if (currency.status !== "success") return gap(currency, now);
		const { base, includesBase, conflict } = currency.facts;
		if (currency.revision.head !== head) return moved();
		const revision = { head, base, target, source };
		Object.assign(material, { includesBase, conflict });
		let attention;
		if (scope === "currency") {
			if (conflict) attention = "conflict";
		} else {
			// A landing check consumes both sets of facts but cannot speak for CI
			// or review. A landing hold cannot silence either responsibility.
			if (scope === "ci" || scope === "landing") {
				const ci = await ask("ci-status");
				if (ci.status !== "success") return gap(ci, now);
				if (ci.revision !== head) return moved();
				material.ci = { state: ci.facts.state, failures: ci.facts.failures.length,
					digest: digest([ci.facts.checks, ci.facts.statuses, ci.facts.workflows]),
					failureDigest: digest(ci.facts.failures) };
				if (scope === "ci" && ci.facts.failures.length) attention = "ci";
			}
			if (scope === "review" || scope === "landing") {
				const feedback = await ask("pr-feedback");
				if (feedback.status !== "success") return gap(feedback, now);
				if (feedback.revision !== head) return moved();
				material.feedback = feedbackFacts(feedback.facts);
				const previous = lastSuccess?.material?.feedback;
				const changed = previous ? previous.digest !== material.feedback.digest || lastSuccess.revision.head !== head :
					material.feedback.unresolved > 0 || feedback.facts.reviews.some(review =>
						review.commit === head && review.state === "CHANGES_REQUESTED");
				// Retain an undelivered change through a busy turn, retry or read gap.
				const pending = lastSuccess?.material?.feedbackPending;
				const delivered = record.delivery?.matter === pending && record.delivery?.outcome === "delivered";
				if (scope === "review" && (changed || pending && !delivered)) {
					material.feedbackPending = digest([key, "feedback", head, material.feedback.digest]);
					attention = "feedback";
				}
			}
			// The head is bracketed inside each Examination. Recheck the live
			// base too: a stable PR base reference is not a stable branch tip.
			const final = await ask("branch-currency");
			if (final.status !== "success") return gap(final, now);
			if (final.revision.head !== head || final.revision.base !== base || final.facts.conflict !== conflict ||
				final.facts.includesBase !== includesBase) return moved();
		}
		return { key, scope, coverage: "covered", revision, observedAt: now(), material, invalidateDependents: true,
			attention: scope === responsibility ? attention : undefined };
	}

	function decide(record, { material, revision, attention }) {
		if (material.state !== "open") return { discharge: material.state };
		if (!attention || !record.authority.includes("notify")) return;
		const { head, base } = revision;
		const subject = record.key.split(":run:")[0];
		const reason = attention === "ci" ? "CI failed" : attention === "feedback" ? "Review or feedback changed" : "Merge conflict";
		const evidence = attention === "ci" ? material.ci.failureDigest : attention === "feedback" ? material.feedback.digest : base;
		return { remembrance: { matter: digest([record.key, attention, head, evidence]),
			text: `${reason} for ${subject} at ${head}. Check current evidence and existing authority before acting.` } };
	}
	return { examine, decide };
}
