# licenses —— 分发时必须随包附带的许可证全文

这个目录里的每个文件都是**某个第三方组件许可证要求随分发附带**的原文。
打包时由 [PenPad.spec](../PenPad.spec) 的 `('licenses/*', 'licenses')` 整体收进
`_internal/licenses/`。少一个都算分发不合规。

| 文件 | 组件 | 许可证 | 出处 |
|---|---|---|---|
| `ffmpeg-LGPL-2.1.txt` | FFmpeg 7.1.1 | LGPL-2.1-or-later | 与 `vendor/ffmpeg-slim/LICENSE.txt` 同一份 |
| `cryptography-LICENSE.APACHE` | cryptography 50.0.2 | Apache-2.0 | PyPI wheel 内 `dist-info/licenses/` |
| `cryptography-LICENSE.BSD` | cryptography 50.0.2 | BSD-3-Clause | 同上（双许可，二选一） |
| `cffi-LICENSE` | cffi 2.1.1 | MIT | PyPI wheel 内 `dist-info/licenses/` |
| `segno-LICENSE` | segno（vendored） | BSD-3-Clause | `third_party/segno/LICENSE` |
| `PyInstaller-COPYING.txt` | PyInstaller 6.22.3 bootloader | GPL-2.0 **+ 例外条款** | PyPI wheel 内 `dist-info/licenses/` |
| `Python-PSF-LICENSE.txt` | CPython 3.11 | PSF License | Python 安装目录 `LICENSE.txt` |
| `setuptools-LICENSE` | setuptools 65.5.0 | MIT | PyPI wheel 内 `dist-info/` |

> **PyInstaller 那条最容易被误解**：它的 bootloader 是 GPL-2.0，但带一条明确的例外，
> 用它打包出来的程序**不受 GPL 约束**，可以闭源、可以商用。那份 COPYING.txt 就是
> 这个例外的依据，所以必须随包带。

组件清单和分发检查清单见 [THIRD-PARTY-NOTICES.md](../THIRD-PARTY-NOTICES.md)。
