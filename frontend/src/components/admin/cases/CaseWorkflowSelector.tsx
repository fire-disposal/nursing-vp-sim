import { Paper, SegmentedControl, Stack, Text } from "@mantine/core";
import {
	CASE_WORKFLOWS,
	workflowOf,
	isCaseWorkflowId,
	type CaseWorkflowId,
} from "./case-workflows";

export function CaseWorkflowSelector({
	workflow,
	onChange,
	readOnly = false,
}: {
	workflow: string | undefined;
	onChange: (workflow: CaseWorkflowId) => void;
	readOnly?: boolean;
}) {
	const current = workflowOf(workflow);
	return (
		<Paper withBorder p="md">
			<Stack gap="sm">
				<Text size="sm" fw={600}>训练类型</Text>
				<SegmentedControl
					fullWidth
					aria-label="训练类型"
					value={current.id}
					disabled={readOnly}
					onChange={(value) => {
						if (isCaseWorkflowId(value)) onChange(value);
					}}
					data={CASE_WORKFLOWS.map((item) => ({
						value: item.id,
						label: item.label,
					}))}
				/>
				<Text size="xs" c="dimmed">{current.description}</Text>
			</Stack>
		</Paper>
	);
}
