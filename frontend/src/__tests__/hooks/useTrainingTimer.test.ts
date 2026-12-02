import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useTrainingTimer } from "@/hooks/useTrainingTimer";

const { warning } = vi.hoisted(() => ({ warning: vi.fn() }));
vi.mock("@/components/Toast", () => ({ useToast: () => ({ warning }) }));

beforeEach(() => {
	vi.useFakeTimers();
	warning.mockClear();
});
afterEach(() => {
	cleanup();
	vi.useRealTimers();
});

describe("训练计时校准", () => {
	it("本地递减，服务端轮询不会重复触发剩余时间提醒", () => {
		const onTimeUp = vi.fn();
		const { result, rerender } = renderHook(
			({ seconds }) => useTrainingTimer({ initialRemainingSeconds: seconds, enabled: true, onTimeUp }),
			{ initialProps: { seconds: 290 } },
		);
		expect(warning).toHaveBeenCalledExactlyOnceWith("训练时间剩余 5 分钟");
		act(() => vi.advanceTimersByTime(1000));
		expect(result.current.remaining).toBe(289);
		rerender({ seconds: 275 });
		expect(result.current.remaining).toBe(275);
		expect(warning).toHaveBeenCalledTimes(1);
		rerender({ seconds: 120 });
		rerender({ seconds: 105 });
		expect(warning).toHaveBeenCalledTimes(2);
		expect(warning).toHaveBeenLastCalledWith("训练时间剩余 2 分钟");
	});

	it("到期后服务端校准不会再次触发自动交卷", () => {
		const onTimeUp = vi.fn();
		const { rerender } = renderHook(
			({ seconds }) => useTrainingTimer({ initialRemainingSeconds: seconds, enabled: true, onTimeUp }),
			{ initialProps: { seconds: 1 } },
		);
		act(() => vi.advanceTimersByTime(1000));
		expect(onTimeUp).toHaveBeenCalledTimes(1);
		rerender({ seconds: 0 });
		expect(onTimeUp).toHaveBeenCalledTimes(1);
	});
});
