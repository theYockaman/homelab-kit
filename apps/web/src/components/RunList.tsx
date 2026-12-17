import { Link } from "react-router-dom";
import { Badge, DataState } from "@theyockaman/ui";
import type { Run } from "../api";
import { ago, runStatus } from "../lib/format";
import type { Load } from "../lib/useLoad";

export function RunList({ runs, showHost = true }: { runs: Load<Run[]>; showHost?: boolean }) {
  return (
    <DataState
      loading={runs.loading && !runs.data}
      error={runs.error}
      empty={runs.data?.length === 0}
      onRetry={runs.reload}
      skeleton="list"
      emptyState={{ icon: "list-checks", title: "No runs yet", compact: true }}
    >
      <ul className="run-list">
        {runs.data?.map((run) => {
          const status = runStatus(run.status);
          return (
            <li key={run.id}>
              <Link to={`/runs/${run.id}`} className="run-link">
                <span className="run-what">
                  <strong>
                    {run.action === "install" ? "" : `${run.action} `}
                    {run.task_id}
                  </strong>
                  {showHost && <span className="muted"> on {run.host_name}</span>}
                  {run.dry_run && <Badge variant="info">dry run</Badge>}
                  {run.delete_data && <Badge variant="danger">deletes data</Badge>}
                </span>
                <span className="muted small run-summary">{run.error ?? run.summary}</span>
                <span className="run-when muted small">
                  {ago(run.created_at)} · {run.created_by}
                </span>
                <Badge variant={status.variant} dot>
                  {status.label}
                </Badge>
              </Link>
            </li>
          );
        })}
      </ul>
    </DataState>
  );
}
