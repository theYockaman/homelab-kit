/** One run: what it did, live while it runs (the log is polled every second until the run finishes). */

import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Alert, Badge, Button, Card, CodeBlock, DescriptionList, ErrorState, type LogLevel, LogViewer, PageHeader, Skeleton, useToast } from "@theyockaman/ui";
import { type LogLine, type Run, runsApi } from "../api";
import { ago, isFinished, messageOf, runStatus } from "../lib/format";
import { useSession } from "../session";

const LEVELS: Record<string, LogLevel> = {
  info: "info",
  step: "info",
  ok: "success",
  change: "success",
  would: "warn",
  skip: "debug",
  output: "debug",
  warn: "warn",
  error: "error",
};

export function RunPage() {
  const { id } = useParams();
  const runId = Number(id);
  const { isAdmin } = useSession();
  const toast = useToast();
  const [run, setRun] = useState<Run | null>(null);
  const [lines, setLines] = useState<LogLine[]>([]);
  const [error, setError] = useState<unknown>(null);
  const last = useRef(0);

  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    last.current = 0;
    setLines([]);
    setRun(null);
    const poll = async () => {
      try {
        const [current, more] = await Promise.all([runsApi.get(runId), runsApi.log(runId, last.current)]);
        if (stopped) return;
        if (more.length) {
          last.current = more[more.length - 1]?.seq ?? last.current;
          setLines((before) => [...before, ...more]);
        }
        setRun(current);
        if (!isFinished(current.status)) {
          timer = setTimeout(poll, 1000);
        } else if (more.length) {
          timer = setTimeout(poll, 300); // pick up the last lines written as it finished
        }
      } catch (e) {
        if (!stopped) setError(e);
      }
    };
    void poll();
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
    };
  }, [runId]);

  if (error) return <ErrorState title="Couldn't load this run" description={messageOf(error)} />;
  if (!run) return <Skeleton lines={10} />;
  const status = runStatus(run.status);

  const cancel = async () => {
    try {
      const result = await runsApi.cancel(run.id);
      if (result.cancelled) toast.info("Stopping after the current step");
    } catch (e) {
      toast.error("Couldn't cancel", { description: messageOf(e) });
    }
  };

  return (
    <div className="stack-lg">
      <PageHeader
        back={{ href: "/runs", label: "Runs" }}
        title={`${run.action === "install" ? "Install" : run.action} ${run.task_id}`}
        description={
          <>
            on {run.host_id ? <Link to={`/hosts/${run.host_id}`}>{run.host_name}</Link> : run.host_name} · started by {run.created_by}{" "}
            {ago(run.created_at)}
          </>
        }
        badges={
          <>
            <Badge variant={status.variant} dot>
              {status.label}
            </Badge>
            {run.dry_run && <Badge variant="info">Dry run</Badge>}
            {run.delete_data && <Badge variant="danger">Deletes data</Badge>}
          </>
        }
        actions={
          isAdmin &&
          !isFinished(run.status) && (
            <Button variant="secondary" leftIcon="stop" onClick={cancel}>
              Cancel
            </Button>
          )
        }
      />
      {run.error && (
        <Alert variant="danger" title="It stopped">
          {run.error}
        </Alert>
      )}
      {run.summary && !run.error && (
        <Alert variant={run.dry_run ? "info" : "success"} title={run.dry_run ? "Dry run finished: nothing was changed" : "Finished"}>
          {run.summary}
        </Alert>
      )}
      <LogViewer
        lines={lines.map((line) => ({ time: line.at, level: LEVELS[line.level] ?? "info", message: line.text, source: line.level }))}
        maxHeight="60vh"
      />
      {Object.keys(run.params).length > 0 && (
        <Card title="Settings used">
          <DescriptionList
            items={Object.entries(run.params).map(([key, value]) => ({
              label: key,
              value: typeof value === "object" ? <CodeBlock code={JSON.stringify(value, null, 2)} plain /> : String(value),
            }))}
          />
        </Card>
      )}
    </div>
  );
}
