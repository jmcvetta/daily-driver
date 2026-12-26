import { randomUUID } from "node:crypto";

const MESSAGE = "daily-driver.remembrance";

// A custom message is a queue ticket, not the Remembrance. Only the verified
// conversation gets its text. Never replay a ticket from the session journal.
function ticket(message) {
	return message.role === "custom" && message.customType === MESSAGE;
}

/** Deliver on this Omp instance only, under a durable single-turn reservation. */
export function installIntonation(pi, identity, report) {
	let active;

	function bound(owner, ctx) {
		try { return owner.live() && identity(ctx) === owner.agent; }
		catch { return false; }
	}

	function current(turn, ctx) {
		if (!bound(turn.owner, ctx)) return false;
		const record = turn.store(turn.key, "inspect", turn);
		return record.lifecycle === "active" && record.delivery?.request === turn.request &&
			record.delivery.running && !record.holds.includes(turn.scope) &&
			!record.recheck.some(item => item.scope === turn.scope);
	}

	function finish(turn, outcome) {
		if (active !== turn) return;
		active = undefined;
		try {
			turn.store(turn.key, "endDelivery", {
				responsibility: turn.responsibility, request: turn.request, outcome,
				uncertain: outcome === "interrupted" && turn.tools.size > 0,
			});
			turn.owner.refresh();
		} catch { report(turn.ctx, "Remembrancer delivery termination unavailable"); }
	}

	pi.on("agent_end", (event, ctx) => {
		const turn = active;
		if (!turn || event.willContinue || event.isTerminal === false ||
			ctx.sessionManager.getSessionId() !== turn.session ||
			!event.messages?.some(message => ticket(message) && message.details?.id === turn.id)) return;
		const last = event.messages.at(-1);
		const normal = last?.role === "assistant" && last.stopReason === "stop";
		finish(turn, !turn.admitted ? "failed" : normal ? "delivered" : "interrupted");
	});

	pi.on("tool_call", (event, ctx) => {
		if (!active?.admitted || active.session !== ctx.sessionManager.getSessionId()) return;
		if (!current(active, ctx)) return { block: true, reason: "Remembrance stopped or fenced" };
		active.tools.add(event.toolCallId);
	});
	pi.on("tool_result", (event, ctx) => {
		if (active?.admitted && !event.isError && active.session === ctx.sessionManager.getSessionId()) {
			active.tools.delete(event.toolCallId);
		}
	});

	return {
		queue(owner, ctx, record, { matter, text }) {
			if (typeof text !== "string" || !text.trim()) throw new Error("Missing Remembrance text");
			const { key, responsibility, revision } = record;
			const store = owner.rmb.store;
			if (!bound(owner, ctx)) return;
			const busy = Boolean(active) || !ctx.isIdle() || ctx.hasPendingMessages();
			const queued = store(key, "queue", { responsibility, revision, matter, busy, scope: record.scope });
			if (!queued) return;
			const turn = { owner, ctx, store, key, responsibility, scope: record.scope, request: queued.delivery.request,
				id: randomUUID(), session: ctx.sessionManager.getSessionId(), text, tools: new Set() };
			active = turn;
			// Omp can fold an aside into history without starting a turn after
			// a native result was fenced. Request a distinct next turn instead.
			// An enqueue rejection is not evidence that an admitted turn ended.
			const refused = () => { if (!turn.admitted) finish(turn, "failed"); };
			try {
				Promise.resolve(pi.sendMessage({ customType: MESSAGE, content: "", display: false,
					attribution: "agent", details: { id: turn.id } }, { deliverAs: "nextTurn", triggerTurn: true })).catch(refused);
			} catch { refused(); }
		},
		context(messages, ctx) {
			if (!messages.some(ticket)) return messages;
			const turn = active;
			return messages.flatMap(message => {
				if (!ticket(message)) return [message];
				if (!turn || message.details?.id !== turn.id || turn.session !== ctx.sessionManager.getSessionId()) return [];
				try {
					if (current(turn, ctx) && (turn.admitted || !ctx.hasPendingMessages() && messages.at(-1) === message)) {
						if (!turn.admitted) {
							turn.store(turn.key, "conversation", {
								responsibility: turn.responsibility, request: turn.request, revision: turn.request,
							});
							turn.admitted = true;
						}
						return [{ ...message, content: turn.text, details: undefined }];
					}
				} catch { report(ctx, "Remembrancer admission fenced"); }
				if (messages.at(-1) === message || turn.admitted) ctx.abort();
				return [];
			});
		},
		cancel(ctx) {
			if (active?.admitted && active.session === ctx.sessionManager.getSessionId() && !current(active, ctx)) ctx.abort();
		},
		disconnect() {
			// Shutdown is not a terminal event. Keep the durable fence intact.
			if (active?.admitted) active.ctx.abort();
			active = undefined;
		},
	};
}
