import { type ReactNode, useLayoutEffect, useRef } from "react";
import type { ClinicalEvidence, ClinicalScenario } from "@/api/clinical-reasoning";
import { APP_TIME_ZONE, formatDateTime } from "@/utils/date";
import type { buildConversationFlow, ConversationEntry } from "./conversation-flow";

export function EvidenceNotes({ items }: { items: readonly ClinicalEvidence[] }) {
	if (items.length === 0) return null;
	return (
		<dl className="cr-evidence" aria-label="已获得的资料">
			{items.map((item) => (
				<div key={item.finding_id}>
					<dt>{item.label}</dt>
					{item.note && <dd>{item.note}</dd>}
				</div>
			))}
		</dl>
	);
}

function Entry({ item }: { item: ConversationEntry }) {
	const message = item.kind === "message";
	const who = message ? (item.role === "patient" ? "患者" : item.role === "student" ? "我" : "记录") : "操作记录";
	return (
		<article className="cr-entry" data-role={message ? item.role : item.kind} data-entry-key={item.key}>
			<div className="cr-entry-meta">
				<span>{who}</span>
				{item.createdAt && Number.isFinite(Date.parse(item.createdAt)) && (
					<time dateTime={item.createdAt} title={formatDateTime(item.createdAt)}>
						{new Date(item.createdAt).toLocaleTimeString("zh-CN", { timeZone: APP_TIME_ZONE, hour: "2-digit", minute: "2-digit", hour12: false })}
					</time>
				)}
				{message && item.sending && <span role="status">发送中…</span>}
			</div>
			{message ? (
				<p className="cr-message">{item.content}</p>
			) : (
				<p className="cr-message"><strong>{item.label}</strong><span className="cr-receipt"> · {item.kind === "observe" ? "已获取" : "已执行"}</span></p>
			)}
			<EvidenceNotes items={item.evidence} />
		</article>
	);
}

export function ConversationFeed({
	scenario, flow, children,
}: {
	scenario: ClinicalScenario;
	flow: ReturnType<typeof buildConversationFlow>;
	children?: ReactNode;
}) {
	const viewport = useRef<HTMLDivElement>(null);
	const follow = useRef(true);
	const { entries, initialEvidence, unplacedActions, unplacedEntries, unplacedEvidence } = flow;
	useLayoutEffect(() => {
		if (follow.current && viewport.current) viewport.current.scrollTop = viewport.current.scrollHeight;
	});
	const hasUnplaced = unplacedEvidence.length + unplacedEntries.length + unplacedActions.length > 0;
	return (
		<div
			className="cr-feed"
			ref={viewport}
			onScroll={() => {
				const node = viewport.current;
				if (node) follow.current = node.scrollHeight - node.scrollTop - node.clientHeight < 80;
			}}
		>
			<div className="cr-feed-inner" role="log" aria-label="训练会话" aria-live="polite">
				<section className="cr-brief" aria-label="开场简报">
					<p className="cr-entry-meta">{scenario.setting || "训练场景"}</p>
					<h1>{scenario.title || "开始本次训练"}</h1>
					{scenario.summary && <p>{scenario.summary}</p>}
					{scenario.learner_brief && <p className="cr-task">{scenario.learner_brief}</p>}
					<EvidenceNotes items={initialEvidence} />
				</section>
				{hasUnplaced && (
					<section className="cr-unplaced" aria-label="已获取资料">
						<h2>已获取资料</h2>
						<p className="cr-entry-meta">以下记录没有完整的来源或时间，未编入发生顺序。</p>
						<EvidenceNotes items={unplacedEvidence} />
						{unplacedActions.map((action) => <p key={action.id}>{action.label} · 已记录</p>)}
						{unplacedEntries.map((item) => <Entry key={item.key} item={item} />)}
					</section>
				)}
				{entries.map((item) => <Entry key={item.key} item={item} />)}
				{children}
			</div>
		</div>
	);
}
