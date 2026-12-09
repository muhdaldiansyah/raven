# Third-party components

The MIT license in this repository applies to Raven's own source, not to external models, packages or binaries. The standard installer downloads these separately. Keep the applicable upstream notices and license files with any redistribution.

| Component | Version or artifact | License / upstream |
| --- | --- | --- |
| llama.cpp | b13041, platform-specific archives | [MIT](https://github.com/ggml-org/llama.cpp/blob/b13041/LICENSE) · [release](https://github.com/ggml-org/llama.cpp/releases/tag/b13041) |
| prompt_toolkit | 3.0.52 | [BSD license metadata](https://pypi.org/project/prompt_toolkit/3.0.52/) · [source](https://github.com/prompt-toolkit/python-prompt-toolkit) |
| DDGS | 9.16.1 | [MIT](https://pypi.org/project/ddgs/9.16.1/) |
| Qwen3.5-4B GGUF | Q4_K_M, ggml-org | [Apache-2.0, model card](https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF) |
| Qwen4-35B-A3B | Base model, optional | [Apache-2.0, Qwen](https://huggingface.co/Qwen/Qwen4-35B-A3B) |
| Qwen4-35B-A3B GGUF | AD-IQ2-PLE4-Mixed-v1, AtomicChat, optional | [Apache-2.0, conversion details](https://huggingface.co/AtomicChat/Qwen4-35B-A3B-GGUF) |

## Starter model provenance

- Repository: `ggml-org/Qwen3.5-4B-GGUF`
- Revision: `8d43d974efc48399cb58957ad49c8b26bf5a109c`
- File: `Qwen3.5-4B-Q4_K_M.gguf`
- Bytes: 3,032,091,584
- Expected SHA-256: `217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14`

These are the installer pins in [assets.py](raven/setup/assets.py); no local artifact was independently hashed during preparation.

## Optional Qwen4 provenance

AtomicChat's public model card lists the two AD-IQ2-PLE4-Mixed-v1 shards (23,390,925,088 bytes combined), derived from an Unsloth quantization of Qwen4. Both shards are required. Raven does not ship or automatically download them. The local files have not been matched to an immutable upstream revision and SHA-256 in this review. Users should verify origin, license and file integrity before use; a matching filename alone is not proof.

[Apache License 2.0 text](licenses/Apache-2.0.txt) (standard text from the [SPDX license list](https://github.com/spdx/license-list-data/blob/main/text/Apache-2.0.txt)).

Python packages install additional dependencies (including wcwidth, click, lxml and primp); their licenses and versions are supplied by their distributions. This list is not a complete dependency SBOM or redistribution clearance. Review the actual installed distributions before bundling or redistributing them.
