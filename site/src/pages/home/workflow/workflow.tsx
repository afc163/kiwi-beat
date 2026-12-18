import { DocsLink, Icon } from '@galacean/docs-site';
import { useState, type KeyboardEvent } from 'react';
import Jump from '../../../assets/workflow/jump.svg?react';
import Symbols from '../../../assets/workflow/symbols.svg?react';
import type { HomeContent } from '../home-content';
import { stepNumber, workflowSteps, type WorkflowStep } from './steps';
import './workflow.css';

function Actor({ step }: { step: WorkflowStep }) {
  const { Icon: Mark, label } = step.actor;
  return <span className="workflow-role" data-role={step.role}><Mark aria-hidden="true" />{label}</span>;
}

type FramesProps = {
  label: string;
  steps: WorkflowStep[];
  current: number;
  onSelect: (index: number) => void;
};

function Frames({ label, steps, current, onSelect }: FramesProps) {
  function moveFocus(event: KeyboardEvent<HTMLOListElement>) {
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    const list = event.currentTarget;
    const forward = getComputedStyle(list).direction === 'rtl' ? -1 : 1;
    let next: number;

    switch (event.key) {
      case 'ArrowRight': next = current + forward; break;
      case 'ArrowLeft': next = current - forward; break;
      case 'ArrowDown': next = current + 1; break;
      case 'ArrowUp': next = current - 1; break;
      case 'Home': next = 0; break;
      case 'End': next = steps.length - 1; break;
      default: return;
    }
    event.preventDefault();
    if (next < 0 || next >= steps.length) return;
    onSelect(next);
    list.querySelectorAll('button')[next].focus();
  }

  return (
    <ol className="workflow-frames" role="list" aria-label={label} onKeyDown={moveFocus}>
      {steps.map((step, index) => (
        <li key={step.id}>
          <button type="button" aria-pressed={current === index} aria-controls="workflow-view"
            aria-label={`${step.number} · ${step.title} · ${step.actor.label}`}
            tabIndex={current === index ? 0 : -1} onClick={() => onSelect(index)}>
            <span className="workflow-number">{step.number}</span>
            <step.Art className="workflow-art" aria-hidden="true" />
          </button>
          <strong>{step.short}</strong>
          <Actor step={step} />
        </li>
      ))}
    </ol>
  );
}

export function Workflow(content: HomeContent) {
  const { t } = content;
  const steps = workflowSteps(content);
  const [current, setCurrent] = useState(0);
  const active = steps[current];

  return (
    <section id="workflow" className="workflow" aria-labelledby="workflow-title">
      <Symbols className="workflow-symbols" aria-hidden="true" />
      <h2 id="workflow-title">{t.workflowTitle}</h2>
      <p className="workflow-intro">{t.workflowIntro}</p>
      <div className="storyboard">
        <div id="workflow-view" className="workflow-view">
          <div className="workflow-stage" key={active.id}>
            {active.id === 'prompt' ? (
              <>
                <Jump className="workflow-jump" aria-hidden="true" />
                <span className="workflow-speech">{t.workflowPrompt}</span>
              </>
            ) : <active.Art className="workflow-illustration" aria-hidden="true" />}
          </div>
          <div className="workflow-chapter">
            <div className="workflow-copy" aria-live="polite" aria-atomic="true">
              {/* Overlap the descriptions so the longest translation sets the height for all steps. */}
              {steps.map((step, index) => (
                <div key={step.id} aria-hidden={index !== current}>
                  <div className="workflow-meta">
                    <span dir="ltr">{step.number} / {stepNumber(steps.length)}</span>
                    <Actor step={step} />
                  </div>
                  <h3>{step.title}</h3>
                  <p>{step.detail}</p>
                </div>
              ))}
            </div>
            <div className="workflow-actions">
              <DocsLink to={active.href}>{active.linkLabel} <Icon name="arrow" /></DocsLink>
              <div className="workflow-controls">
                <button type="button" className="home-icon-button" aria-label={t.workflowPrevious}
                  disabled={current === 0} onClick={() => setCurrent(current - 1)}>
                  <Icon name="chevronLeft" />
                </button>
                <button type="button" className="home-icon-button" aria-label={t.workflowNext}
                  disabled={current === steps.length - 1} onClick={() => setCurrent(current + 1)}>
                  <Icon name="chevronRight" />
                </button>
              </div>
            </div>
          </div>
        </div>
        <Frames label={t.workflowSteps} steps={steps} current={current} onSelect={setCurrent} />
      </div>
    </section>
  );
}
