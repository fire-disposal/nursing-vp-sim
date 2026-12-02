import { Button, Group, NativeSelect, Text } from "@mantine/core";
import { IconStethoscope } from "@tabler/icons-react";
import { useState } from "react";
import type { ClinicalJudgmentState } from "@/api/clinical-reasoning";

/** 操作是会话中的一次请求；这里只选择动作，结果回到会话流。 */
export function ActionPicker({ state, disabled, onObserve, onAct }: {
	state: ClinicalJudgmentState;
	disabled: boolean;
	onObserve: (findingId: string) => void;
	onAct: (objectiveId: string) => void;
}) {
	const [selected, setSelected] = useState("");
	const findings = state.available_findings.map((item) => ({ value: `observe:${item.finding_id}`, label: item.label }));
	const actions = state.objectives.must_act.filter((item) => item.available && !item.completed)
		.map((item) => ({ value: `act:${item.id}`, label: item.label }));
	const choice = [...findings, ...actions].find((item) => item.value === selected);
	return (
		<details className="cr-tools">
			<summary><IconStethoscope size={16} aria-hidden />检查与行动</summary>
			{findings.length + actions.length === 0 ? (
				<Text size="sm" c="dimmed" py="xs">暂时没有可用操作，可以继续对话。</Text>
			) : (
				<Group gap="sm" align="flex-end" wrap="nowrap" py="sm">
					<NativeSelect
						label="选择一项操作"
						value={choice?.value ?? ""}
						onChange={(event) => setSelected(event.currentTarget.value)}
						disabled={disabled}
						data={[
							{ value: "", label: "选择检查或行动…" },
							...(findings.length ? [{ group: "检查", items: findings }] : []),
							...(actions.length ? [{ group: "行动", items: actions }] : []),
						]}
						style={{ flex: 1, minWidth: 0 }}
					/>
					<Button variant="light" color="teal" disabled={disabled || !choice} onClick={() => {
						if (!choice || disabled) return;
						const [kind, ...parts] = choice.value.split(":");
						const id = parts.join(":");
						if (kind === "observe") onObserve(id); else onAct(id);
					}}>执行</Button>
				</Group>
			)}
		</details>
	);
}
