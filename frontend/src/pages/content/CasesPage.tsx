import { Button } from "@mantine/core";
import { IconPlus, IconUserSearch } from "@tabler/icons-react";
import { Link } from "react-router-dom";
import { useState } from "react";
import CasesTab from "@/components/admin/CasesTab";
import { newCasePath } from "@/components/admin/cases/CaseForm";
import ExportButton from "@/components/ExportButton";
import PageHeader from "@/components/ui/page-header";

export default function CasesPage() {
	// 导出跟随列表筛选（筛选状态在 CasesTab 里，故由它回传）
	const [exportParams, setExportParams] = useState<Record<string, unknown>>({});
	return (
		<CasesTab
			onExportParamsChange={setExportParams}
			renderHeader={() => (
				<PageHeader
					title="病例库"
					subtitle="正式训练病例：创建、编辑与管理虚拟患者病例"
					icon={IconUserSearch}
					actions={
						<>
							<ExportButton endpoint="/cases/export" filename="病例列表" params={exportParams} />
							<Button
								component={Link}
								to={newCasePath()}
								size="sm"
								leftSection={<IconPlus size={14} />}
							>
								新建病例
							</Button>
						</>
					}
				/>
			)}
		/>
	);
}
