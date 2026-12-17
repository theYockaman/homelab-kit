import { Card, PageHeader } from "@theyockaman/ui";
import { runsApi } from "../api";
import { RunList } from "../components/RunList";
import { useLoad } from "../lib/useLoad";

export function RunsPage() {
  const runs = useLoad((signal) => runsApi.list({ limit: 100 }, signal), []);
  return (
    <div className="stack-lg">
      <PageHeader title="Runs" description="Every task run, newest first, with its full log." />
      <Card flush>
        <RunList runs={runs} />
      </Card>
    </div>
  );
}
