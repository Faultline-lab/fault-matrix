import React, { useEffect, useId, useState } from "react";
import type {
  ConfigDocumentResponse,
  ConfigSaveResponse,
  ConfigValidateResponse,
} from "../../api/jobsQueries";
import { useSaveConfig, useValidateConfig } from "../../api/jobsQueries";
import { errorMessage } from "../ui/error-state";
import { InlineNotice } from "../ui/inline-notice";
import { Button } from "../ui/button";
import { Field, TextArea } from "./fields";
import { ChecksPanel } from "./ChecksPanel";

export interface YamlTabProps {
  project: string;
  doc: ConfigDocumentResponse | null;
  readOnly: boolean;
  onSaved: (response: ConfigSaveResponse) => void;
}

export function YamlTab({ project, doc, readOnly, onSaved }: YamlTabProps) {
  const [yamlText, setYamlText] = useState(doc?.yaml_text ?? "");
  const [result, setResult] = useState<
    ConfigSaveResponse | ConfigValidateResponse | null
  >(null);
  const save = useSaveConfig();
  const validate = useValidateConfig();
  const editorId = useId();

  useEffect(() => {
    setYamlText(doc?.yaml_text ?? "");
  }, [doc?.yaml_text]);

  const error = save.error ?? validate.error;
  const canSubmit = yamlText.trim().length > 0 && !readOnly;

  return (
    <div className="space-y-3">
      <Field
        label="faultmatrix.yaml"
        htmlFor={editorId}
        hint={
          doc?.tests_file
            ? `Tests are read from ${doc.tests_file} for this setup.`
            : "Paste the full setup document. Save validates it before replacing the file."
        }
      >
        <TextArea
          id={editorId}
          value={yamlText}
          onChange={(event) => {
            setYamlText(event.target.value);
            setResult(null);
          }}
          placeholder={"name: my-setup\nagent:\n  command: [python, -m, my_agent]\n"}
          spellCheck={false}
          className="min-h-[320px] font-mono text-xs leading-relaxed"
        />
      </Field>

      <div className="flex flex-wrap gap-2">
        <Button
          variant="secondary"
          onClick={() => {
            validate.mutate(
              { project, yaml_text: yamlText },
              { onSuccess: setResult }
            );
          }}
          loading={validate.isPending}
          disabled={!canSubmit}
        >
          Validate YAML
        </Button>
        <Button
          variant="primary"
          onClick={() => {
            save.mutate(
              { project, yaml_text: yamlText, overwrite: true },
              {
                onSuccess: (response) => {
                  setYamlText(response.yaml_text);
                  setResult(response);
                  onSaved(response);
                },
              }
            );
          }}
          loading={save.isPending}
          disabled={!canSubmit}
        >
          Save YAML
        </Button>
      </div>

      {Boolean(error) && (
        <InlineNotice kind="error" title="The server rejected the setup">
          {errorMessage(error)}
        </InlineNotice>
      )}
      {result && <ChecksPanel checks={result.checks} plan={result.plan} />}
    </div>
  );
}
