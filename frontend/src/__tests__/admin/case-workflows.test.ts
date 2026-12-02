import { describe, expect, it } from "vitest";
import { getDefaultCaseJson } from "@/components/admin/cases/CaseEditorState";
import { withWorkflowTemplate } from "@/components/admin/cases/case-workflows";

describe("病例训练模板", () => {
	it("两种训练类型往返只保留公共元数据，不残留另一类型的字段", () => {
		const history = {
			...getDefaultCaseJson(),
			name: "低氧病例",
			description: "识别与处置",
			activities: { physical_exam: { config: { vital_signs: {} } } },
		};

		const reasoning = withWorkflowTemplate(history, "clinical_reasoning");
		expect(reasoning.workflow).toBe("clinical_reasoning");
		expect(reasoning.name).toBe("低氧病例");
		expect(reasoning.description).toBe("识别与处置");
		expect(reasoning.findings).toBeDefined();
		expect(reasoning.activities).toBeUndefined();
		expect(reasoning.required_inquiries).toBeUndefined();

		const back = withWorkflowTemplate(reasoning, "history_taking");
		expect(back.workflow).toBe("history_taking");
		expect(back.name).toBe("低氧病例");
		expect(back.findings).toBeUndefined();
		expect(back.scenario).toBeUndefined();
		expect(back.rubric).toBeUndefined();
	});
});
