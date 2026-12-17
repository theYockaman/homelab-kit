/**
 * Run one of a task's actions on a host. A dry run (the default) only checks and reports what would change. A real
 * run asks first; deleting data asks for the host's name.
 */

import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Alert, Button, Checkbox, type JSONSchema, Modal, SchemaForm, SegmentedControl, Switch, useConfirm } from "@theyockaman/ui";
import { type Host, runsApi, type TaskInfo } from "../api";
import { messageOf, withoutBlanks } from "../lib/format";

export function RunDialog({ host, task, action: initial, onClose }: { host: Host; task: TaskInfo; action?: string; onClose: () => void }) {
  const navigate = useNavigate();
  const confirm = useConfirm();
  const [actionId, setActionId] = useState(initial ?? task.actions[0]?.id ?? "install");
  const action = task.actions.find((a) => a.id === actionId) ?? task.actions[0];
  const [dryRun, setDryRun] = useState(true);
  const [deleteData, setDeleteData] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const schema = useMemo(() => {
    const raw = { ...(action?.params ?? {}) } as JSONSchema;
    delete raw.title;
    delete raw.description;
    return raw;
  }, [action]);
  const hasFields = Object.keys(schema.properties ?? {}).length > 0;

  if (!action) return null;

  const start = async (values: Record<string, unknown>) => {
    setError(null);
    const wipe = !dryRun && deleteData && action.can_delete_data;
    if (!dryRun) {
      const ok = await confirm(
        wipe
          ? {
              title: `${action.title} ${task.title} and delete its data?`,
              description: `This removes ${task.title}'s data on ${host.name} for good. Type the host's name to go ahead.`,
              confirmLabel: "Delete and run",
              destructive: true,
              confirmText: host.name,
            }
          : {
              title: `${action.title} ${task.title} on ${host.name}?`,
              description: "This changes the server. Steps that are already done are skipped.",
              confirmLabel: "Run it",
            },
      );
      if (!ok) return;
    }
    setBusy(true);
    try {
      const run = await runsApi.start({
        host_id: host.id,
        task_id: task.id,
        action: action.id,
        params: withoutBlanks(values) as Record<string, unknown>,
        dry_run: dryRun,
        delete_data: wipe,
        confirm: dryRun ? "" : wipe ? host.name : "yes",
      });
      navigate(`/runs/${run.id}`);
    } catch (e) {
      setError(messageOf(e));
      setBusy(false);
    }
  };

  return (
    <Modal open onClose={onClose} title={`${task.title} on ${host.name}`} description={task.summary} size="lg">
      <div className="stack">
        {task.actions.length > 1 && (
          <SegmentedControl
            aria-label="Action"
            value={actionId}
            onChange={(value) => {
              setActionId(value);
              setDeleteData(false);
            }}
            options={task.actions.map((a) => ({ value: a.id, label: a.title }))}
          />
        )}
        {task.notes && <Alert variant="info">{task.notes}</Alert>}
        <SchemaForm
          key={action.id}
          schema={schema}
          onSubmit={(values) => start(values as Record<string, unknown>)}
          actions={
            <div className="run-options">
              <Switch
                label={dryRun ? "Dry run: only show what would change" : "Real run: change the server"}
                checked={dryRun}
                onChange={(e) => setDryRun(e.target.checked)}
              />
              {action.can_delete_data && !dryRun && (
                <Checkbox label="Also delete its data (settings, databases)" checked={deleteData} onChange={(e) => setDeleteData(e.target.checked)} />
              )}
              {error && (
                <Alert variant="danger" role="alert">
                  {error}
                </Alert>
              )}
              <div className="form-actions">
                <Button variant="ghost" onClick={onClose}>
                  Cancel
                </Button>
                <Button type="submit" loading={busy} variant={!dryRun && deleteData ? "danger" : "primary"} leftIcon={dryRun ? "eye" : "play"}>
                  {dryRun ? "Dry run" : action.title}
                </Button>
              </div>
            </div>
          }
        />
        {!hasFields && <p className="muted small">Nothing to fill in.</p>}
      </div>
    </Modal>
  );
}
