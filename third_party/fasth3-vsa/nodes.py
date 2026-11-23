from .vsa import apply_vsa_patch, inspect_vsa_model


class FastH3VSAPatch:
    DESCRIPTION = (
        "Runs FastVideo FastH3 checkpoints through Comfy Kitchen's learned VSA path. "
        "The preview checkpoint is T2VA-only and was trained for 10% retained video blocks."
    )

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "model": ("MODEL",),
                "keep_percent": (
                    "FLOAT",
                    {
                        "default": 10.0,
                        "min": 0.5,
                        "max": 50.0,
                        "step": 0.5,
                        "tooltip": "FastH3 was trained at 10%, equivalent to 90% VSA sparsity.",
                    },
                ),
                "min_tokens": (
                    "INT",
                    {
                        "default": 0,
                        "min": 0,
                        "max": 1048576,
                        "step": 512,
                        "tooltip": "Use dense attention below this sequence length. Zero forces VSA for every eligible call.",
                    },
                ),
                "failure_mode": (
                    ["error", "dense_fallback"],
                    {
                        "default": "error",
                        "tooltip": "Error proves VSA really ran; dense_fallback keeps rendering after a kernel failure.",
                    },
                ),
                "allow_unsupported_conditioning": (
                    "BOOLEAN",
                    {
                        "default": False,
                        "tooltip": "Allow FL2VA/Ref2VA layouts even though the preview checkpoint was distilled only for T2VA.",
                    },
                ),
                "verbose": ("BOOLEAN", {"default": True}),
            }
        }

    RETURN_TYPES = ("MODEL", "STRING")
    RETURN_NAMES = ("model", "preflight")
    FUNCTION = "patch"
    CATEGORY = "model_patches/optimization"
    EXPERIMENTAL = True

    def patch(
        self,
        model,
        keep_percent,
        min_tokens,
        failure_mode,
        allow_unsupported_conditioning,
        verbose,
    ):
        patched, report = apply_vsa_patch(
            model,
            keep_percent=float(keep_percent),
            min_tokens=int(min_tokens),
            strict=failure_mode == "error",
            allow_unsupported_conditioning=bool(allow_unsupported_conditioning),
            verbose=bool(verbose),
        )
        return patched, report


class FastH3VSAInspect:
    DESCRIPTION = "Reports whether a loaded model and the active Comfy Kitchen build are ready for FastH3 VSA."

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"model": ("MODEL",)}}

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("report",)
    FUNCTION = "inspect"
    CATEGORY = "model_patches/optimization"
    EXPERIMENTAL = True

    def inspect(self, model):
        return (inspect_vsa_model(model),)


NODE_CLASS_MAPPINGS = {
    "FastH3VSAPatch": FastH3VSAPatch,
    "FastH3VSAInspect": FastH3VSAInspect,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "FastH3VSAPatch": "FastH3 VSA Patch (Experimental)",
    "FastH3VSAInspect": "FastH3 VSA Inspect",
}
