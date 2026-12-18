"""Rule-based router: AgentInput -> PipelineName."""

from __future__ import annotations

from typing import List, Mapping

from .core.errors import RouterError
from .core.types import AgentInput, OutputFormat, PipelineName


def _text_particle_id_clash(inp: AgentInput) -> List[str]:
    """Text spec ids (incl. defaulted ``txt_N``) that are also Particle Layer ids.

    Both become DSL layer ids, which must be globally unique; a clash would
    otherwise surface as a model failure after the text id repair.
    """
    particle_ids = {
        str(layer.get("id"))
        for effect in inp.particle_effects or []
        if isinstance(effect, Mapping)
        for layer in effect.get("particle_layers") or []
        if isinstance(layer, Mapping)
    }
    return sorted({str(spec.get("id")) for spec in inp.text_layers if isinstance(spec, Mapping)} & particle_ids)


class Router:
    @staticmethod
    def route(inp: AgentInput) -> PipelineName:
        # --- Edit modes take precedence and allow empty text ---
        has_base = bool(inp.base_dsl or inp.parent_run_id)
        # "targeted" = caller named specific layers (replacement implies targets).
        targeted = bool(inp.target_layers or inp.replacement_assets)
        # "global edit" = meta / canvas change applied in code (needs a base).
        global_edit = bool(inp.meta_overrides or (inp.canvas_size_explicit and has_base))
        has_particles = bool(inp.particle_effects)

        if has_particles and (
            has_base
            or inp.edit_instruction
            or inp.regenerate
            or targeted
            or global_edit
        ):
            raise RouterError("particle_effects works in generation requests only, not together with edit fields")

        # A redo and the targeted / global edit fields exclude each other: a
        # clash is an error (clearer than ignoring a field). canvas_size does
        # not count: a redo may regenerate onto a new canvas.
        if inp.regenerate and (targeted or inp.meta_overrides):
            raise RouterError(
                "a redo (regenerate) does not take the targeted edit fields "
                "(target_layers/meta_overrides/replacement_assets); send them in separate requests"
            )
        if not inp.regenerate:
            # Targeted / global edit: named layers, or a global meta / canvas
            # change. Either one routes to EDIT_LAYERS, ahead of EDIT_DSL, so
            # meta_overrides is never dropped silently.
            if targeted or global_edit:
                return PipelineName.EDIT_LAYERS
            # Anchored whole-DSL edit: a natural-language instruction and no
            # targeted / global field. A regenerate=True request was turned
            # into a generation by normalize_for_run and never gets here.
            if inp.edit_instruction and inp.edit_instruction.strip():
                return PipelineName.EDIT_DSL
        if not isinstance(inp.text, str) or not inp.text.strip():
            raise RouterError("AgentInput.text must not be empty")
        if inp.text_layers:
            if inp.ref_image_url:
                raise RouterError("text_layers works with layer_urls only, not with ref_image_url")
            if not inp.layer_urls:
                raise RouterError("text_layers needs layer_urls")
            clash = _text_particle_id_clash(inp)
            if clash:
                raise RouterError(f"text_layers ids clash with particle_layers ids: {clash}")
        if has_particles:
            if inp.ref_image_url:
                raise RouterError("particle_effects works with already split layer_urls only, not with ref_image_url")
            if not inp.layer_urls:
                raise RouterError("particle_effects needs layer_urls")
            if inp.output_format != OutputFormat.IR:
                raise RouterError("a particle_effects request supports IR/DSL output only")
            return PipelineName.WITH_PARTICLE_EFFECTS
        if inp.ref_image_url and inp.layer_urls:
            raise RouterError(
                "ref_image_url and layer_urls cannot be given together; "
                "the reference-image mode produces the layer URLs itself"
            )
        if inp.ref_image_url:
            return PipelineName.FROM_REF_IMAGE
        if inp.layer_urls:
            return PipelineName.WITH_LAYER_URLS
        return PipelineName.TEXT_ONLY
