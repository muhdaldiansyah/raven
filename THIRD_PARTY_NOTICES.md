# Third-Party Notices

Raven's own source code is licensed under the Apache License 2.0; see [LICENSE](LICENSE). This file covers the separate components that Raven downloads or uses.

Raven does not redistribute the components below. Setup downloads them from the pinned upstream locations listed here, and each component keeps its own license. Runtime and model downloads are verified against pinned sizes and SHA-256 values; Python packages are installed from PyPI into Raven's private `.raven/` folder, and their license files accompany the installed packages.

## Inference runtime and models

| Component | Used for | Upstream (pinned) | License |
|---|---|---|---|
| llama.cpp (base `b13041` and optional `b13368` for the verified Default on Apple Silicon and the M2 Ora profile) | local inference server | https://github.com/ggml-org/llama.cpp (tag `b13368` = `v1.2.0` @ `7b923e60af99239b876f33c192b736623ab573cf`) | MIT. [MIT license text](#llamacpp-mit-license), "Copyright (c) 2023-2026 The ggml authors" |
| Qwen3.5-4B Q4_K_M GGUF (Default model) | chat model | `ggml-org/Qwen3.5-4B-GGUF` @ `8d43d974efc48399cb58957ad49c8b26bf5a109c`, from `Qwen/Qwen3.5-4B` (Qwen team, Alibaba Cloud) | Apache-2.0. [Apache-2.0 license text](#qwen-models-apache-license-20) |
| Kapitsa 0.2.45 (optional, Apple Silicon with macOS 14 or later) | local inference server for the Default | https://github.com/nace-ai/kapitsa release `v0.2.45`, asset `kapitsa-0.2.45-darwin-arm64.tar.gz` (SHA-256 `ed5dc8906ec430cf79f9710ba1df143581aaa930082365c015ecd543bcfaa836`) | Apache-2.0, "Copyright 2026 Nace AI". The archive carries its LICENSE and its own THIRD_PARTY_NOTICES |
| Qwen3.5-4B MLX 4-bit KQuant (with Kapitsa) | chat model | `nace-ai/Qwen3.5-4B-MLX` @ `9f7d3278cdab59ea0d8c23c25f89987b36e8cd89` (Nace AI's quantization of `Qwen/Qwen3.5-4B`), fetched by `kapitsa pull 4b` | Apache-2.0. [Apache-2.0 license text](#qwen-models-apache-license-20) |
| Qwen3.5-4B MTP head (with Kapitsa) | speculative drafting | the `mtp.*` weights of `Qwen/Qwen3.5-4B` @ `851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a`, extracted by `kapitsa pull` | Apache-2.0. [Apache-2.0 license text](#qwen-models-apache-license-20) |
| Qwen3.5-4B DFlash draft, Q4_K_M GGUF (optional, `python3 -m raven.setup.installer --dflash`) | speculative decoding draft | `Anbeeld/Qwen3.5-4B-DFlash-GGUF` @ `a79bafa7f383f8627f925250f547fe1ebbc43ff6` (a GGUF quantization by Anbeeld of `z-lab/Qwen3.5-4B-DFlash` @ `9a1996ccf887b79ab3af4fcbf8c1d1f4b5658bcf`, by z-lab; DFlash, arXiv:2602.06036; derived from `Qwen/Qwen3.5-4B`) | Apache-2.0. [Apache-2.0 license text](#qwen-models-apache-license-20) |
| Qwen3-ASR 1.7B MLX 8-bit (optional, `/voice`) | speech recognition | `mlx-community/Qwen3-ASR-1.7B-8bit` @ `a8379a2e2f9e313c9292cdf1af4055ab56d50d55` | Apache-2.0. [Apache-2.0 license text](#qwen-models-apache-license-20) |
| Silero VAD (optional, `/voice`) | detecting the end of speech | https://github.com/snakers4/silero-vad @ `7e30209a3e901f9842f81b225f3e93d8199902b1` | MIT |
| Piper voice `id_ID-news_tts-medium` (optional, `/voice`) | spoken replies | `rhasspy/piper-voices` @ `97f2183611472245675bc257b5849a85ad0e853e` | Repository MIT. Its model card lists training data under **CC BY-NC-SA 4.0, noncommercial**. Check it before any commercial use |

`kapitsa pull` also fetches the original [z-lab/Qwen3.5-4B-DFlash](https://huggingface.co/z-lab/Qwen3.5-4B-DFlash/tree/9a1996ccf887b79ab3af4fcbf8c1d1f4b5658bcf) drafter by z-lab (Apache-2.0). The optional `--dflash` installation keeps it for Kapitsa.

The GGUF and MLX files are modified forms (converted and quantized) of the original models. None of the
upstream repositories ships a NOTICE file. The Apache-2.0 text below is the text as
published in `Qwen/Qwen3.5-4B` @ `851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a`.

The pinned upstream revisions above are the public provenance record. An earlier private study (InferLab EXP-002) recorded the same provenance and is not publicly available.

Models you select yourself, including the optional Qwen4 Ora model and any other GGUF in `models/`, are never downloaded by Raven and remain under their own licenses.

## Python packages

All of these are optional and installed on request into `.raven/`. Their license files accompany the installed packages, for example under `.raven/documents-*/` for the document wheels.

| Package | Purpose | License |
|---|---|---|
| Iroh 1.2.0 ([PyPI](https://pypi.org/project/iroh/1.2.0/)) | Peer networking: QUIC transport, endpoint keys and tickets | MIT or Apache-2.0, Copyright 2025 N0, INC. Both license files ship in the wheel under `iroh-1.2.0.dist-info/licenses/`. |
| prompt_toolkit 3.0.52 and its dependency wcwidth | Full terminal UI | BSD-3-Clause and MIT, respectively |
| Pyflakes 3.4.0 | Static name checks for edited Python files | MIT |
| python-docx 1.2.0 and python-pptx 1.0.2 | New Word and PowerPoint files | MIT |
| XlsxWriter 3.3.6 | New Excel workbooks | BSD-2-Clause |
| lxml 6.2.1 | Office XML processing | BSD-3-Clause |
| pypdf 7.4.0 | PDF extraction, creation and incremental updates | BSD-3-Clause |
| piper-tts 1.8.0 (`/voice`) | Speech synthesis, only in the separate voice process | **GPL-3.0-or-later** |
| pywebrtc-audio 0.2.0 (`/duplex`) | WebRTC echo cancellation, only in the separate voice process | Apache-2.0. The bundled WebRTC code is BSD-3-Clause |
| mlx-audio 0.6.10, onnxruntime, sounddevice, NumPy and dependencies (`/voice`) | Speech recognition and audio devices, pinned in `raven/voice/requirements.txt` | Their own licenses, installed in `.raven/voice-env/` |
| Pillow 13.0.0 and typing_extensions 4.16.0 | Office library dependencies | MIT-CMU and PSF-2.0, respectively |

## License texts

### llama.cpp MIT license

```text
MIT License

Copyright (c) 2023-2026 The ggml authors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### Qwen models Apache License 2.0

```text

                                 Apache License
                           Version 2.0, January 2004
                        http://www.apache.org/licenses/

   TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION

   1. Definitions.

      "License" shall mean the terms and conditions for use, reproduction,
      and distribution as defined by Sections 1 through 9 of this document.

      "Licensor" shall mean the copyright owner or entity authorized by
      the copyright owner that is granting the License.

      "Legal Entity" shall mean the union of the acting entity and all
      other entities that control, are controlled by, or are under common
      control with that entity. For the purposes of this definition,
      "control" means (i) the power, direct or indirect, to cause the
      direction or management of such entity, whether by contract or
      otherwise, or (ii) ownership of fifty percent (50%) or more of the
      outstanding shares, or (iii) beneficial ownership of such entity.

      "You" (or "Your") shall mean an individual or Legal Entity
      exercising permissions granted by this License.

      "Source" form shall mean the preferred form for making modifications,
      including but not limited to software source code, documentation
      source, and configuration files.

      "Object" form shall mean any form resulting from mechanical
      transformation or translation of a Source form, including but
      not limited to compiled object code, generated documentation,
      and conversions to other media types.

      "Work" shall mean the work of authorship, whether in Source or
      Object form, made available under the License, as indicated by a
      copyright notice that is included in or attached to the work
      (an example is provided in the Appendix below).

      "Derivative Works" shall mean any work, whether in Source or Object
      form, that is based on (or derived from) the Work and for which the
      editorial revisions, annotations, elaborations, or other modifications
      represent, as a whole, an original work of authorship. For the purposes
      of this License, Derivative Works shall not include works that remain
      separable from, or merely link (or bind by name) to the interfaces of,
      the Work and Derivative Works thereof.

      "Contribution" shall mean any work of authorship, including
      the original version of the Work and any modifications or additions
      to that Work or Derivative Works thereof, that is intentionally
      submitted to Licensor for inclusion in the Work by the copyright owner
      or by an individual or Legal Entity authorized to submit on behalf of
      the copyright owner. For the purposes of this definition, "submitted"
      means any form of electronic, verbal, or written communication sent
      to the Licensor or its representatives, including but not limited to
      communication on electronic mailing lists, source code control systems,
      and issue tracking systems that are managed by, or on behalf of, the
      Licensor for the purpose of discussing and improving the Work, but
      excluding communication that is conspicuously marked or otherwise
      designated in writing by the copyright owner as "Not a Contribution."

      "Contributor" shall mean Licensor and any individual or Legal Entity
      on behalf of whom a Contribution has been received by Licensor and
      subsequently incorporated within the Work.

   2. Grant of Copyright License. Subject to the terms and conditions of
      this License, each Contributor hereby grants to You a perpetual,
      worldwide, non-exclusive, no-charge, royalty-free, irrevocable
      copyright license to reproduce, prepare Derivative Works of,
      publicly display, publicly perform, sublicense, and distribute the
      Work and such Derivative Works in Source or Object form.

   3. Grant of Patent License. Subject to the terms and conditions of
      this License, each Contributor hereby grants to You a perpetual,
      worldwide, non-exclusive, no-charge, royalty-free, irrevocable
      (except as stated in this section) patent license to make, have made,
      use, offer to sell, sell, import, and otherwise transfer the Work,
      where such license applies only to those patent claims licensable
      by such Contributor that are necessarily infringed by their
      Contribution(s) alone or by combination of their Contribution(s)
      with the Work to which such Contribution(s) was submitted. If You
      institute patent litigation against any entity (including a
      cross-claim or counterclaim in a lawsuit) alleging that the Work
      or a Contribution incorporated within the Work constitutes direct
      or contributory patent infringement, then any patent licenses
      granted to You under this License for that Work shall terminate
      as of the date such litigation is filed.

   4. Redistribution. You may reproduce and distribute copies of the
      Work or Derivative Works thereof in any medium, with or without
      modifications, and in Source or Object form, provided that You
      meet the following conditions:

      (a) You must give any other recipients of the Work or
          Derivative Works a copy of this License; and

      (b) You must cause any modified files to carry prominent notices
          stating that You changed the files; and

      (c) You must retain, in the Source form of any Derivative Works
          that You distribute, all copyright, patent, trademark, and
          attribution notices from the Source form of the Work,
          excluding those notices that do not pertain to any part of
          the Derivative Works; and

      (d) If the Work includes a "NOTICE" text file as part of its
          distribution, then any Derivative Works that You distribute must
          include a readable copy of the attribution notices contained
          within such NOTICE file, excluding those notices that do not
          pertain to any part of the Derivative Works, in at least one
          of the following places: within a NOTICE text file distributed
          as part of the Derivative Works; within the Source form or
          documentation, if provided along with the Derivative Works; or,
          within a display generated by the Derivative Works, if and
          wherever such third-party notices normally appear. The contents
          of the NOTICE file are for informational purposes only and
          do not modify the License. You may add Your own attribution
          notices within Derivative Works that You distribute, alongside
          or as an addendum to the NOTICE text from the Work, provided
          that such additional attribution notices cannot be construed
          as modifying the License.

      You may add Your own copyright statement to Your modifications and
      may provide additional or different license terms and conditions
      for use, reproduction, or distribution of Your modifications, or
      for any such Derivative Works as a whole, provided Your use,
      reproduction, and distribution of the Work otherwise complies with
      the conditions stated in this License.

   5. Submission of Contributions. Unless You explicitly state otherwise,
      any Contribution intentionally submitted for inclusion in the Work
      by You to the Licensor shall be under the terms and conditions of
      this License, without any additional terms or conditions.
      Notwithstanding the above, nothing herein shall supersede or modify
      the terms of any separate license agreement you may have executed
      with Licensor regarding such Contributions.

   6. Trademarks. This License does not grant permission to use the trade
      names, trademarks, service marks, or product names of the Licensor,
      except as required for reasonable and customary use in describing the
      origin of the Work and reproducing the content of the NOTICE file.

   7. Disclaimer of Warranty. Unless required by applicable law or
      agreed to in writing, Licensor provides the Work (and each
      Contributor provides its Contributions) on an "AS IS" BASIS,
      WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or
      implied, including, without limitation, any warranties or conditions
      of TITLE, NON-INFRINGEMENT, MERCHANTABILITY, or FITNESS FOR A
      PARTICULAR PURPOSE. You are solely responsible for determining the
      appropriateness of using or redistributing the Work and assume any
      risks associated with Your exercise of permissions under this License.

   8. Limitation of Liability. In no event and under no legal theory,
      whether in tort (including negligence), contract, or otherwise,
      unless required by applicable law (such as deliberate and grossly
      negligent acts) or agreed to in writing, shall any Contributor be
      liable to You for damages, including any direct, indirect, special,
      incidental, or consequential damages of any character arising as a
      result of this License or out of the use or inability to use the
      Work (including but not limited to damages for loss of goodwill,
      work stoppage, computer failure or malfunction, or any and all
      other commercial damages or losses), even if such Contributor
      has been advised of the possibility of such damages.

   9. Accepting Warranty or Additional Liability. While redistributing
      the Work or Derivative Works thereof, You may choose to offer,
      and charge a fee for, acceptance of support, warranty, indemnity,
      or other liability obligations and/or rights consistent with this
      License. However, in accepting such obligations, You may act only
      on Your own behalf and on Your sole responsibility, not on behalf
      of any other Contributor, and only if You agree to indemnify,
      defend, and hold each Contributor harmless for any liability
      incurred by, or claims asserted against, such Contributor by reason
      of your accepting any such warranty or additional liability.

   END OF TERMS AND CONDITIONS

   APPENDIX: How to apply the Apache License to your work.

      To apply the Apache License to your work, attach the following
      boilerplate notice, with the fields enclosed by brackets "[]"
      replaced with your own identifying information. (Don't include
      the brackets!)  The text should be enclosed in the appropriate
      comment syntax for the file format. We also recommend that a
      file or class name and description of purpose be included on the
      same "printed page" as the copyright notice for easier
      identification within third-party archives.

   Copyright 2026 Alibaba Cloud

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at

       http://www.apache.org/licenses/LICENSE-2.0

   Unless required by applicable law or agreed to in writing, software
   distributed under the License is distributed on an "AS IS" BASIS,
   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
   See the License for the specific language governing permissions and
   limitations under the License.
```

## Optional local experiments

Raven adapts source from the author's Tarsier and Tetra projects. See the
[migration manifest](docs/architecture/unified-v1/README.md) for revisions.
The WriteSAE implementation references [JackYoung27/writesae](https://github.com/JackYoung27/writesae/tree/c46283e3f052ea0c693f9ad422a733d62c736309)
([MIT notice](docs/architecture/unified-v1/WriteSAE-LICENSE.txt)).
The S0 protocol references [JackYoung27/s0-tuning](https://github.com/JackYoung27/s0-tuning/tree/fb4f561ae46e6888b36cf945a579ccd30ec75833)
and the Python evaluation uses a separately supplied [OpenAI HumanEval](https://github.com/openai/human-eval/tree/b9453e8f1865df0a0057a1383767caa400acfbcf) archive.
No upstream checkpoint, upstream conversion source tree, HumanEval dataset
or optional Python distribution is included.
