import { z } from "zod";

export const secretFormSchema = z.object({
	provider: z.enum(["deepseek", "openai", "anthropic", "google"]),
	label: z.string().min(1, "请输入标签"),
	baseUrl: z
		.string()
		.optional()
		.refine((v) => !v || /^https?:\/\/.+/.test(v), {
			message: "请输入完整 URL（含 https://）",
		}),
	rawKey: z.string().optional(),
	monthlyLimit: z.number().min(0).nullable(),
	/** 计费单价（¥ / 1M tokens）：成本归因直接用它，缺了只能按后端默认值记假账。 */
	priceInput: z.number().min(0).nullable().refine((value) => value != null, { message: "请填写人民币输入单价" }),
	priceOutput: z.number().min(0).nullable().refine((value) => value != null, { message: "请填写人民币输出单价" }),
	priority: z.number().int().min(0),
	modelOverride: z.string().nullable(),
}).refine((values) => values.provider === "deepseek" || Boolean(values.modelOverride?.trim()), {
	path: ["modelOverride"], message: "此供应商必须填写模型名称",
});

export type SecretFormValues = z.input<typeof secretFormSchema>;
