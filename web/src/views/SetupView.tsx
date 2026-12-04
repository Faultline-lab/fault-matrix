import React, { useId, useState } from "react";
import {
  useDemoProject,
  useWorkspace,
  useWorkspaceConfig,
  useWorkspaceProjects,
  type ConfigSaveResponse,
} from "../api/jobsQueries";
import { useTitle } from "../lib/useTitle";
import { errorMessage } from "../components/ui/error-state";
import { InlineNotice, type NoticeKind } from "../components/ui/inline-notice";
import { Input } from "../components/ui/input";
import { Button } from "../components/ui/button";
import { Section } from "../components/ui/panel";
import { PageHeader } from "../components/ui/page-header";
import { QueryBoundary } from "../components/ui/query-boundary";
import { Select } from "../components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../components/ui/tabs";
import { ChecksPanel } from "../components/setup/ChecksPanel";
import { Field } from "../components/setup/fields";
import { JobRunner } from "../components/setup/JobRunner";
import { SetupWizard } from "../components/setup/SetupWizard";
import { YamlTab } from "../components/setup/YamlTab";

interface Notice {
  kind: NoticeKind;
  message: string;
}

export function SetupView() {
  useTitle("Setup & Run");

  const workspaceQuery = useWorkspace();
  const projectsQuery = useWorkspaceProjects();
  const [projectChoice, setProjectChoice] = useState<string | null>(null);
  const [newProject, setNewProject] = useState("");
  const [tab, setTab] = useState("wizard");
  const [notice, setNotice] = useState<Notice | null>(null);
  const [lastSave, setLastSave] = useState<ConfigSaveResponse | null>(null);

  const selectedProject =
    projectChoice ?? workspaceQuery.data?.active_project ?? ".";
  const targetProject = newProject.trim() || selectedProject;
  const configQuery = useWorkspaceConfig(selectedProject);
  const demo = useDemoProject();
  const readOnly = workspaceQuery.data?.write_enabled === false;
  const configVersion = configQuery.dataUpdatedAt;
  const editorKey = `${selectedProject}:${configVersion}`;
  const projectId = useId();
  const newProjectId = useId();

  const projectOptions = (projectsQuery.data?.projects ?? []).map((project) => ({
    value: project.project,
    label:
      project.project === "."
        ? `${project.name} (workspace root)`
        : `${project.name} (${project.project})`,
  }));
  if (!projectOptions.some((option) => option.value === selectedProject)) {
    projectOptions.push({ value: selectedProject, label: selectedProject });
  }

  const retry = () => {
    void workspaceQuery.refetch();
    void projectsQuery.refetch();
    void configQuery.refetch();
  };

  const handleSaved = (response: ConfigSaveResponse) => {
    setLastSave(response);
    if (!response.valid) {
      setNotice({
        kind: "error",
        message: "The setup file was not saved because it failed validation.",
      });
      return;
    }
    setNotice({ kind: "success", message: "Saved faultmatrix.yaml." });
    setProjectChoice(response.project);
    setNewProject("");
  };

  const createDemo = () => {
    const demoProject = newProject.trim() || "fault-matrix-demo";
    demo.mutate(
      { project: demoProject, force: false },
      {
        onSuccess: (response) => {
          setLastSave(response);
          setNotice({
            kind: "success",
            message: `Created the offline demo in ${response.project}.`,
          });
          setProjectChoice(response.project);
          setNewProject("");
        },
      }
    );
  };

  return (
    <div className="space-y-4">
      <PageHeader
        title="Setup & Run"
        eyebrow="Workspace"
        description="Create or edit the setup file, check the plan, then run the search."
      />

      {notice && (
        <InlineNotice kind={notice.kind}>{notice.message}</InlineNotice>
      )}
      {lastSave && (
        <ChecksPanel checks={lastSave.checks} plan={lastSave.plan} />
      )}

      <QueryBoundary
        pending={
          workspaceQuery.isPending ||
          projectsQuery.isPending ||
          configQuery.isPending
        }
        error={
          workspaceQuery.error ?? projectsQuery.error ?? configQuery.error
        }
        onRetry={retry}
      >
        <div className="space-y-4">
          {readOnly && (
            <InlineNotice kind="info" title="Read-only workspace">
              This dashboard is bound to a non-loopback host. Setup and run
              actions are disabled; you can still read the setup file.
            </InlineNotice>
          )}

          <Section title="Project">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Project folder" htmlFor={projectId}>
                <Select
                  id={projectId}
                  label="Project folder"
                  value={selectedProject}
                  onValueChange={(value) => {
                    setProjectChoice(value);
                    setNewProject("");
                    setNotice(null);
                    setLastSave(null);
                  }}
                  options={projectOptions}
                  className="w-full"
                />
              </Field>
              <Field
                label="New project folder"
                htmlFor={newProjectId}
                hint="Optional. Saving and running use this new folder instead of the selected project."
              >
                <Input
                  id={newProjectId}
                  value={newProject}
                  onChange={(event) => {
                    setNewProject(event.target.value);
                    setNotice(null);
                    setLastSave(null);
                  }}
                  placeholder="my-agent"
                  autoComplete="off"
                  spellCheck={false}
                />
              </Field>
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-3">
              <Button
                variant="secondary"
                onClick={createDemo}
                loading={demo.isPending}
                disabled={readOnly || configQuery.isPending}
              >
                Create offline demo
              </Button>
              <p className="text-2xs text-text-muted">
                The demo is simulated: $0 spend and no API key.
              </p>
            </div>
            {Boolean(demo.error) && (
              <InlineNotice
                kind="error"
                title="Could not create the offline demo"
                className="mt-3"
              >
                {errorMessage(demo.error)}
              </InlineNotice>
            )}
          </Section>

          <Section
            title="Setup file"
            description="Edit the same setup through the four steps or as YAML."
          >
            <Tabs value={tab} onValueChange={setTab} className="space-y-3">
              <TabsList>
                <TabsTrigger value="wizard">Step wizard</TabsTrigger>
                <TabsTrigger value="yaml">YAML editor</TabsTrigger>
              </TabsList>
              <TabsContent
                value="wizard"
                forceMount
                className="data-[state=inactive]:hidden"
              >
                <SetupWizard
                  key={editorKey}
                  project={targetProject}
                  doc={configQuery.data ?? null}
                  readOnly={readOnly}
                  onSaved={handleSaved}
                />
              </TabsContent>
              <TabsContent
                value="yaml"
                forceMount
                className="data-[state=inactive]:hidden"
              >
                <YamlTab
                  key={editorKey}
                  project={targetProject}
                  doc={configQuery.data ?? null}
                  readOnly={readOnly}
                  onSaved={handleSaved}
                />
              </TabsContent>
            </Tabs>
          </Section>

          <JobRunner
            project={targetProject}
            activeJobId={workspaceQuery.data?.active_job_id ?? null}
            writeEnabled={!readOnly}
          />
        </div>
      </QueryBoundary>
    </div>
  );
}
