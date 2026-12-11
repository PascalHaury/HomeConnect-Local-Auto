# Authentication and profile workflow references

The native onboarding implementation was written for HomeConnect-Local-Auto using the Home Assistant APIs and the observed endpoint/profile workflow. Home Connect Direct and Home Connect Profile Downloader were technical references. Their MIT notices are retained here conservatively. Source licensing does not grant authorization to reuse a provider OAuth client registration, token or account.

Home Connect Direct: Copyright (c) 2025 chris_mc1; Copyright (c) 2026 Asmir1975.

Home Connect Profile Downloader: Copyright (c) 2024 bruestel.

Both projects provide the following MIT license:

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

The openHAB binding is EPL-2.0 and was inspected for comparison only. No openHAB source was incorporated. The original Home Connect Local MIT notice remains in [LICENSE](LICENSE).

Home Assistant frontend (Apache-2.0) is inspected and exercised read-only by the developer-only authorization UI validator. No frontend source or custom frontend code is included in this integration. See [UI validation](docs/validation-authorization-ui.md).
