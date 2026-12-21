import siteConfig from '../../../../site.config';
import AgentIcon from '../../../assets/icons/ai.svg?react';
import ModelIcon from '../../../assets/icons/ai-model.svg?react';
import PersonIcon from '../../../assets/icons/person.svg?react';
import Check from '../../../assets/workflow/check.svg?react';
import Compose from '../../../assets/workflow/compose.svg?react';
import Export from '../../../assets/workflow/export.svg?react';
import Layers from '../../../assets/workflow/layers.svg?react';
import Prompt from '../../../assets/workflow/prompt.svg?react';
import PromptStage from '../../../assets/workflow/jump.svg?react';
import CheckStage from '../../../assets/workflow/stage-check.svg?react';
import ComposeStage from '../../../assets/workflow/stage-compose.svg?react';
import ExportStage from '../../../assets/workflow/stage-export.svg?react';
import LayersStage from '../../../assets/workflow/stage-layers.svg?react';
import type { HomeContent } from '../home-content';

function workflowRoles(t: HomeContent['t']) {
  return {
    user: { Icon: PersonIcon, label: t.workflowUser },
    agent: { Icon: AgentIcon, label: t.workflowAgent },
    tool: { Icon: ModelIcon, label: siteConfig.brandLabel },
  };
}

/** `Art` is the small picker thumbnail; `Stage` is the larger animated illustration shown in the stage. */
const steps = [
  { id: 'prompt', role: 'user', guide: 'generation', Art: Prompt, Stage: PromptStage },
  { id: 'assets', role: 'tool', guide: 'layers', Art: Layers, Stage: LayersStage },
  { id: 'compose', role: 'agent', guide: 'dsl-guide', Art: Compose, Stage: ComposeStage },
  { id: 'check', role: 'tool', guide: 'edit-motion', Art: Check, Stage: CheckStage },
  { id: 'export', role: 'tool', guide: 'getting-started', Art: Export, Stage: ExportStage },
] as const;

export function stepNumber(value: number) {
  return String(value).padStart(2, '0');
}

export function workflowSteps({ t, manual }: HomeContent) {
  const roles = workflowRoles(t);

  return steps.map(({ id, role, guide, Art, Stage }, index) => ({
    id, role, Art, Stage,
    actor: roles[role],
    number: stepNumber(index + 1),
    title: t[`${id}Title`],
    short: t[`${id}Short`],
    detail: t[`${id}Detail`],
    linkLabel: t[`${id}Guide`],
    href: manual(guide),
  }));
}

export type WorkflowStep = ReturnType<typeof workflowSteps>[number];
