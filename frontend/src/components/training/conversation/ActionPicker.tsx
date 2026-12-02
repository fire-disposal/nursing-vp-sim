import { Button, Group, NativeSelect, Text } from "@mantine/core";
import { IconStethoscope } from "@tabler/icons-react";
import { useState } from "react";
import type { ConversationAction } from "./types";

/** 服务端只下发当前能执行的操作；结果回到会话流。 */
export function ActionPicker({ actions, disabled, onAction }: {
	actions: readonly ConversationAction[];
	disabled: boolean;
	onAction: (action: ConversationAction) => void;
}) {
	const [selected, setSelected] = useState("");
	const choice = actions.find((item) => item.id === selected);
	return (
		<details className="cr-tools">
			<summary><IconStethoscope size={16} aria-hidden />检查与行动</summary>
			{actions.length === 0 ? (
				<Text size="sm" c="dimmed" py="xs">暂时没有可用操作，可以继续对话。</Text>
			) : (
				<Group gap="sm" align="flex-end" wrap="nowrap" py="sm">
					<NativeSelect
						label="选择一项操作"
						value={choice?.id ?? ""}
						onChange={(event) => setSelected(event.currentTarget.value)}
						disabled={disabled}
						data={[{ value: "", label: "选择检查或行动…" }, ...actions.map((item) => ({ value: item.id, label: item.label }))]}
						style={{ flex: 1, minWidth: 0 }}
					/>
					<Button variant="light" color="teal" disabled={disabled || !choice} onClick={() => {
						if (choice && !disabled) onAction(choice);
					}}>执行</Button>
				</Group>
			)}
		</details>
	);
}
