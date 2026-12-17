/** Everything the app can set up, with the ports each one opens. Pick a host to run one. */

import { useState } from "react";
import { Alert, Button, Card, DataState, PageHeader, Select, Tag } from "@theyockaman/ui";
import { checkOf, type Host, hostsApi, type TaskInfo, tasksApi } from "../api";
import { RunDialog } from "../components/RunDialog";
import { useLoad } from "../lib/useLoad";
import { useSession } from "../session";

function Pick({ task, hosts, onPick, onClose }: { task: TaskInfo; hosts: Host[]; onPick: (host: Host) => void; onClose: () => void }) {
  const ready = hosts.filter((h) => h.trusted && checkOf(h)?.ok);
  const [hostId, setHostId] = useState(String(ready[0]?.id ?? ""));
  if (!ready.length) {
    return (
      <Alert variant="info" title="No host is ready" onClose={onClose}>
        Add a host, trust its key and check it first.
      </Alert>
    );
  }
  return (
    <div className="pick-host">
      <Select
        label={`Run ${task.title} on`}
        value={hostId}
        onChange={(e) => setHostId(e.target.value)}
        options={ready.map((h) => ({ value: String(h.id), label: h.name }))}
      />
      <Button
        onClick={() => {
          const host = ready.find((h) => String(h.id) === hostId);
          if (host) onPick(host);
        }}
      >
        Next
      </Button>
      <Button variant="ghost" onClick={onClose}>
        Cancel
      </Button>
    </div>
  );
}

export function TasksPage() {
  const { isAdmin } = useSession();
  const tasks = useLoad((signal) => tasksApi.list(signal), []);
  const hosts = useLoad((signal) => hostsApi.list(signal), []);
  const [picking, setPicking] = useState<string | null>(null);
  const [running, setRunning] = useState<{ task: TaskInfo; host: Host } | null>(null);
  const groups = [...new Set(tasks.data?.map((t) => t.group))];

  return (
    <div className="stack-lg">
      <PageHeader title="Tasks" description="What the app can set up on an Ubuntu or Debian server. Each one is safe to run again." />
      <DataState loading={tasks.loading} error={tasks.error} onRetry={tasks.reload} skeleton="cards">
        {groups.map((group) => (
          <section key={group} className="stack">
            <h2 className="group-title">{group}</h2>
            <div className="task-grid">
              {tasks.data
                ?.filter((t) => t.group === group)
                .map((task) => (
                  <Card
                    key={task.id}
                    title={task.title}
                    subtitle={task.summary}
                    footer={
                      isAdmin &&
                      (picking === task.id ? (
                        <Pick task={task} hosts={hosts.data ?? []} onClose={() => setPicking(null)} onPick={(host) => setRunning({ task, host })} />
                      ) : (
                        <Button size="sm" variant="secondary" onClick={() => setPicking(task.id)}>
                          Run on a host…
                        </Button>
                      ))
                    }
                  >
                    {task.ports.length > 0 && (
                      <div className="ports">
                        {task.ports.map((port) => (
                          <Tag key={`${port.port}/${port.protocol}`} color="teal">
                            {port.port}/{port.protocol} {port.what}
                          </Tag>
                        ))}
                      </div>
                    )}
                    {task.notes && <p className="muted small">{task.notes}</p>}
                  </Card>
                ))}
            </div>
          </section>
        ))}
      </DataState>
      {running && (
        <RunDialog
          host={running.host}
          task={running.task}
          onClose={() => {
            setRunning(null);
            setPicking(null);
          }}
        />
      )}
    </div>
  );
}
