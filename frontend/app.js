/* global APP_CONFIG */
(function () {
  "use strict";

  const API_BASE = (window.APP_CONFIG && window.APP_CONFIG.apiBaseUrl) || "";

  const form = document.getElementById("upload-form");
  const fileInput = document.getElementById("file");
  const sourceLangEl = document.getElementById("source-language");
  const targetLangEl = document.getElementById("target-language");
  const submitBtn = document.getElementById("submit-btn");
  const statusEl = document.getElementById("status");
  const resultsEl = document.getElementById("results");
  const transcriptEl = document.getElementById("transcript");
  const translationEl = document.getElementById("translation");
  const transcriptLangEl = document.getElementById("transcript-lang");
  const translationLangEl = document.getElementById("translation-lang");

  const POLL_INTERVAL_MS = 5000;
  const MAX_POLLS = 120; // ~10 minutes

  form.addEventListener("submit", async function (event) {
    event.preventDefault();

    if (!API_BASE) {
      showStatus(
        "error",
        "API base URL is not configured. Run the deploy script to generate config.js."
      );
      return;
    }

    const file = fileInput.files[0];
    if (!file) {
      showStatus("error", "Please choose an audio file first.");
      return;
    }

    setBusy(true);
    resultsEl.hidden = true;

    try {
      showStatus("working", "Requesting upload URL...");
      const { uploadUrl, key } = await createUpload(file);

      showStatus("working", "Uploading audio to S3...");
      await uploadFile(uploadUrl, file);

      showStatus("working", "Starting transcription job...");
      const { jobName } = await startTranscription(key, sourceLangEl.value);

      showStatus("working", "Transcribing audio (this can take a few minutes)...");
      const result = await pollTranscription(jobName, targetLangEl.value);

      renderResults(result);
      showStatus("done", "Done.");
    } catch (err) {
      console.error(err);
      showStatus("error", err.message || "Something went wrong.");
    } finally {
      setBusy(false);
    }
  });

  async function createUpload(file) {
    const res = await fetch(`${API_BASE}/uploads`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        filename: file.name,
        contentType: file.type || "application/octet-stream",
      }),
    });
    if (!res.ok) throw new Error(await errorText(res, "Failed to get upload URL"));
    return res.json();
  }

  async function uploadFile(uploadUrl, file) {
    const res = await fetch(uploadUrl, {
      method: "PUT",
      headers: { "Content-Type": file.type || "application/octet-stream" },
      body: file,
    });
    if (!res.ok) throw new Error("Failed to upload file to S3.");
  }

  async function startTranscription(key, sourceLanguage) {
    const res = await fetch(`${API_BASE}/transcriptions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key, sourceLanguage }),
    });
    if (!res.ok) throw new Error(await errorText(res, "Failed to start transcription"));
    return res.json();
  }

  async function pollTranscription(jobName, targetLanguage) {
    const url = `${API_BASE}/transcriptions/${encodeURIComponent(
      jobName
    )}?targetLanguage=${encodeURIComponent(targetLanguage)}`;

    for (let attempt = 0; attempt < MAX_POLLS; attempt++) {
      const res = await fetch(url);
      if (!res.ok) throw new Error(await errorText(res, "Failed to check job status"));
      const data = await res.json();

      if (data.status === "COMPLETED") return data;
      if (data.status === "FAILED") {
        throw new Error(`Transcription failed: ${data.reason || "unknown reason"}`);
      }
      await sleep(POLL_INTERVAL_MS);
    }
    throw new Error("Timed out waiting for transcription to finish.");
  }

  function renderResults(result) {
    transcriptEl.textContent = result.transcript || "(empty)";
    translationEl.textContent = result.translatedText || "(empty)";
    transcriptLangEl.textContent = result.sourceLanguage || "";
    translationLangEl.textContent = result.targetLanguage || "";
    resultsEl.hidden = false;
  }

  function showStatus(kind, message) {
    statusEl.hidden = false;
    statusEl.className = `status status--${kind}`;
    statusEl.textContent = message;
  }

  function setBusy(busy) {
    submitBtn.disabled = busy;
    submitBtn.textContent = busy ? "Working..." : "Transcribe & Translate";
  }

  async function errorText(res, fallback) {
    try {
      const data = await res.json();
      return data.error ? `${fallback}: ${data.error}` : fallback;
    } catch (_) {
      return fallback;
    }
  }

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }
})();
