import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@/__tests__/render";
import type { components } from "@/api/api-types.gen";
import SecretModal from "@/components/admin/monitor/SecretModal";

const mocks = vi.hoisted(() => ({ update: vi.fn().mockResolvedValue({ data: {} }) }));
vi.mock("@/api", async (importOriginal) => ({ ...await importOriginal<typeof import("@/api")>(), updateSecret: mocks.update }));

it("切换供应商清掉旧端点和单价，明确模型后才保存新的原生配置", async () => {
	const secret: components["schemas"]["ApiSecretResponse"] = { key_suffix: "1234", status: "active", call_count_today: 0, total_tokens_today: 0, total_cost_today: 0, monthly_cost_used: 0, created_at: "2026-12-02T00:00:00Z", updated_at: "2026-12-02T00:00:00Z", id: 1, label: "患者会话", provider: "deepseek", base_url: "https://api.deepseek.com", priority: 1, price_input_per_1m: 0.5, price_output_per_1m: 1, monthly_cost_limit: null, model_override: "deepseek-flash" };
	render(<SecretModal open secret={secret} onClose={vi.fn()} onSaved={vi.fn()} />);
	await userEvent.selectOptions(screen.getByLabelText("模型供应商"), "anthropic");
	expect(screen.getByLabelText("API 端点 (Base URL)")).toHaveValue("");
	expect(screen.getByLabelText("输入价格 (¥ / 1M tokens)")).toHaveValue(null);
	await userEvent.click(screen.getByRole("button", { name: "保存" }));
	await screen.findByText("此供应商必须填写模型名称");
	expect(mocks.update).not.toHaveBeenCalled();
	fireEvent.change(screen.getByLabelText("模型名称（必填）"), { target: { value: "configured-native-model" } });
	fireEvent.change(screen.getByLabelText("输入价格 (¥ / 1M tokens)"), { target: { value: "12" } });
	fireEvent.change(screen.getByLabelText("输出价格 (¥ / 1M tokens)"), { target: { value: "24" } });
	await userEvent.click(screen.getByRole("button", { name: "保存" }));
	await waitFor(() => expect(mocks.update).toHaveBeenCalledWith(1, expect.objectContaining({ provider: "anthropic", base_url: "", model_override: "configured-native-model", price_input_per_1m: 12, price_output_per_1m: 24 })));
	expect(screen.getByText(/Pi 返回的美元估算仅供诊断/)).toBeInTheDocument();
});
