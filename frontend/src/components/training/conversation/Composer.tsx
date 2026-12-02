import { Box, Button, Group, Stack, Text, Textarea } from "@mantine/core";
import { IconAlertTriangle, IconArrowUp, IconPencil } from "@tabler/icons-react";
import { useState } from "react";
import { type ConversationSendError, SAFETY_BLOCKED_CODE } from "./useTrainingConversation";

/** 输入与失败恢复共用同一位置，重试继续遵循原回合语义。 */
export function Composer({
	sending,
	sendError,
	locked,
	retryLocked = locked,
	onSend,
	onRetrySend,
}: {
	sending: boolean;
	sendError: ConversationSendError | null;
	/** 新发言的锁定状态；未知结果的原请求可以单独确认。 */
	locked: boolean;
	retryLocked?: boolean;
	onSend: (content: string) => void;
	onRetrySend: () => void;
}) {
	const [draft, setDraft] = useState("");
	const canSend = draft.trim().length > 0 && !sending && !locked && sendError?.retryMode !== "unknown";

	const safetyBlocked = sendError?.code === SAFETY_BLOCKED_CODE;

	const submit = () => {
		if (!canSend) return;
		const text = draft;
		setDraft("");
		onSend(text);
	};

	/** 红线拦截后唯一正确的下一步：把失败的原话放回输入框，由学生自己改写。 */
	const editOriginal = () => {
		if (!sendError) return;
		setDraft(sendError.content);
	};

	return (
		<Box
			className="cr-compose"
		>
			{sendError && (
				<Box className="cr-notice" data-tone="danger" role="alert">
					<IconAlertTriangle size={14} style={{ flexShrink: 0, marginTop: 2 }} aria-hidden />
					<Stack gap={4} style={{ minWidth: 0 }}>
						<Text size="xs" fw={600} style={{ wordBreak: "break-word" }}>
							{sendError.message}
						</Text>
						<Text size="xs" c="dimmed" lh={1.5}>
							{safetyBlocked
								? "这句话已保留。原样重发会再次被拦下，请改一改再发。"
								: sendError.retryMode === "unknown"
									? "本次请求的结果尚未确认，请先重试这一轮；若服务器已保存，会直接取回那次回复。"
									: sendError.retryMode === "failed"
										? "这句话已保存，但患者的回复生成失败。重试会作为新的一轮重新生成。"
										: "请求失败，请按提示处理后重试。"}
						</Text>
						{safetyBlocked ? (
							<Button
								size="compact-xs"
								variant="light"
								color="orange"
								leftSection={<IconPencil size={13} />}
								onClick={editOriginal}
								disabled={locked}
								style={{ alignSelf: "flex-start" }}
							>
								填入原话并修改
							</Button>
						) : (
							<Button
								size="compact-xs"
								variant="light"
								color="orange"
								onClick={onRetrySend}
								disabled={sending || retryLocked}
								style={{ alignSelf: "flex-start" }}
							>
								重试发送
							</Button>
						)}
					</Stack>
				</Box>
			)}
			<Group gap={8} py="xs" align="flex-end" wrap="nowrap">
				<Textarea
					value={draft}
					onChange={(event) => setDraft(event.currentTarget.value)}
					onKeyDown={(event) => {
						if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
							event.preventDefault();
							submit();
						}
					}}
					placeholder={
						sending ? "患者正在回应…" : "对患者说…（Enter 发送，Shift+Enter 换行）"
					}
					aria-label="对患者说的话"
					autosize
					minRows={1}
					maxRows={4}
					disabled={sending || locked}
					style={{ flex: 1 }}
				/>
				<Button
					onClick={submit}
					disabled={!canSend}
					loading={sending}
					aria-label="发送"
					variant="filled"
					color="teal"
					leftSection={sending ? undefined : <IconArrowUp size={15} />}
				>
					发送
				</Button>
			</Group>
		</Box>
	);
}
