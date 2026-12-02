import { ActionIcon, Button, Group, Modal, NativeSelect, SimpleGrid, Stack, Text } from "@mantine/core";
import { schemaResolver, useForm } from "@mantine/form";
import { IconEye, IconEyeOff } from "@tabler/icons-react";
import { useEffect, useState } from "react";
import { createSecret, updateSecret } from "@/api";
import type { components } from "@/api/api-types.gen";
import { useToast } from "@/components/Toast";
import { useConfirm } from "@/components/ui/confirm";

import { TextInput } from "@mantine/core";
import { type SecretFormValues, secretFormSchema } from "@/schemas/secret";

interface SecretModalProps {
	open: boolean;
	secret: components["schemas"]["ApiSecretResponse"] | null;
	onClose: () => void;
	onSaved: () => void;
}

export default function SecretModal({
	open,
	secret,
	onClose,
	onSaved,
}: SecretModalProps) {
	const { success, apiError } = useToast();
	const { confirm } = useConfirm();
	const isEdit = secret != null;
	const [showKey, setShowKey] = useState(false);

	const form = useForm<SecretFormValues>({
		initialValues: {
			label: "",
			provider: "deepseek",
			baseUrl: "",
			rawKey: "",
			monthlyLimit: null,
			priceInput: null,
			priceOutput: null,
			priority: 0,
			modelOverride: null,
		},
		validate: schemaResolver(secretFormSchema),
	});

	useEffect(() => {
		if (open) {
			form.setValues({
				label: secret?.label ?? "",
				provider: secret?.provider ?? "deepseek",
				baseUrl: secret?.base_url || "",
				rawKey: "",
				monthlyLimit: secret?.monthly_cost_limit ?? null,
				priceInput: secret?.price_input_per_1m ?? null,
				priceOutput: secret?.price_output_per_1m ?? null,
				priority: secret?.priority ?? 0,
				modelOverride: secret?.model_override ?? null,
			});
			form.resetDirty();
			form.clearErrors();
		}
	}, [open, secret]);

	const onSubmit = async (values: SecretFormValues) => {
		if (!isEdit && !values.rawKey?.trim()) {
			form.setFieldError("rawKey", "创建时必须填写 API Key");
			return;
		}
		if (values.priceInput == null || values.priceOutput == null) return;
		try {
			const common = {
				provider: values.provider,
				monthly_cost_limit: values.monthlyLimit,
				price_input_per_1m: values.priceInput,
				price_output_per_1m: values.priceOutput,
				priority: values.priority,
				model_override: values.modelOverride?.trim() || null,
			};
			if (isEdit) {
				await updateSecret(secret.id, {
					label: values.label.trim(),
					base_url: values.baseUrl?.trim() || "",
					...common,
				});
				success("密钥已更新");
			} else {
				await createSecret({
					label: values.label.trim(),
					raw_key: values.rawKey?.trim() ?? "",
					base_url: values.baseUrl?.trim() || "",
					...common,
				});
				success("密钥已创建");
			}
			onSaved();
			onClose();
		} catch (e: unknown) {
			apiError(e, "保存失败");
		}
	};
	const requestClose = async () => {
		if (form.isDirty()) {
			const ok = await confirm({ title: "关闭密钥编辑", message: "内容未保存，确定关闭？" });
			if (!ok) return;
		}
		onClose();
	};

	return (
		<Modal
			opened={open}
			onClose={() => {
				void requestClose();
			}}
			title={isEdit ? "编辑密钥凭证" : "添加密钥凭证"}
			size={560}
			centered
			withinPortal
		>
				<form onSubmit={form.onSubmit(onSubmit)}>
					<Stack gap="sm">
						<NativeSelect label="模型供应商" data={[{ value: "deepseek", label: "DeepSeek" }, { value: "openai", label: "OpenAI" }, { value: "anthropic", label: "Anthropic" }, { value: "google", label: "Google" }]} value={form.values.provider} onChange={(event) => { form.setFieldValue("provider", event.currentTarget.value as SecretFormValues["provider"]); form.setFieldValue("baseUrl", ""); form.setFieldValue("modelOverride", null); form.setFieldValue("priceInput", null); form.setFieldValue("priceOutput", null); }} />
						<Text size="xs" c="dimmed">原生多模型目前用于患者会话；既有病例生成与病史采集评分仍使用 DeepSeek。</Text>
						<TextInput
							label="标签" withAsterisk
							placeholder="如: DeepSeek 个人账号"
							{...form.getInputProps("label")}
						/>
						<TextInput
							label="API 端点 (Base URL)"
							placeholder="留空使用供应商默认端点"
							{...form.getInputProps("baseUrl")}
						/>
						{!isEdit && (
							<TextInput
								label="API Key"
								type={showKey ? "text" : "password"}
								placeholder="sk-..."
								{...form.getInputProps("rawKey")}
								rightSection={
									<ActionIcon
										variant="subtle"
										color="gray"
										onClick={() => setShowKey((v) => !v)}
										aria-label={showKey ? "隐藏" : "显示"}
									>
										{showKey ? (
											<IconEyeOff size={16} />
										) : (
											<IconEye size={16} />
										)}
									</ActionIcon>
								}
							/>
						)}
						<TextInput
							label="月度预算上限 (¥, 留空不限制)"
							type="number"
							step="0.01"
							min="0"
							placeholder="如: 100.00"
							{...form.getInputProps("monthlyLimit")}
							value={form.values.monthlyLimit ?? ""}
							onChange={(e) =>
								form.setFieldValue(
									"monthlyLimit",
									e.currentTarget.value === ""
										? null
										: e.currentTarget.valueAsNumber,
								)
							}
						/>
						<SimpleGrid cols={2} spacing="sm">
							<TextInput
								label="输入价格 (¥ / 1M tokens)"
								type="number"
								step="0.01"
								min="0"
								{...form.getInputProps("priceInput")}
								value={form.values.priceInput ?? ""}
								onChange={(e) =>
									form.setFieldValue("priceInput", e.currentTarget.value === "" ? null : e.currentTarget.valueAsNumber)
								}
							/>
							<TextInput
								label="输出价格 (¥ / 1M tokens)"
								type="number"
								step="0.01"
								min="0"
								{...form.getInputProps("priceOutput")}
								value={form.values.priceOutput ?? ""}
								onChange={(e) =>
									form.setFieldValue("priceOutput", e.currentTarget.value === "" ? null : e.currentTarget.valueAsNumber)
								}
							/>
						</SimpleGrid>
						<Text size="xs" c="dimmed" mt={-8}>
							预算与成本统计按这里填写的人民币单价计算；请按你的计费合同填写。Pi 返回的美元估算仅供诊断，不计入人民币账目。
						</Text>
						<TextInput
							label="优先级 (数字越小越优先)" withAsterisk
							type="number"
							step="1"
							min="0"
							{...form.getInputProps("priority")}
							onChange={(e) =>
								form.setFieldValue(
									"priority",
									e.currentTarget.value === ""
										? 0
										: e.currentTarget.valueAsNumber,
								)
							}
						/>
						<TextInput
							label={form.values.provider === "deepseek" ? "模型名称（可选）" : "模型名称（必填）"}
							placeholder={form.values.provider === "deepseek" ? "留空：患者会话使用 deepseek-flash" : "供应商支持的具体模型 ID"}
							{...form.getInputProps("modelOverride")}
							value={form.values.modelOverride ?? ""}
							onChange={(e) =>
								form.setFieldValue("modelOverride", e.currentTarget.value || null)
							}
						/>
					</Stack>
				<Group justify="flex-end" mt="lg" gap="sm">
						<Button variant="outline" type="button" onClick={() => { void requestClose(); }}>
							取消
						</Button>
						<Button type="submit" disabled={form.submitting}>
							{form.submitting ? "保存中..." : "保存"}
						</Button>
				</Group>
				</form>
		</Modal>
	);
}
