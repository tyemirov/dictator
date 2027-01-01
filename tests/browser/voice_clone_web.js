// Run with playwright-cli run-code --filename=tests/browser/voice_clone_web.js on the local demo.
async (demo) => {
  const page = await demo.context().newPage();
  const assert = (condition, message) => {
    if (!condition) throw new Error(message);
  };
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  try {
    // Use a synthetic microphone and a local WAV response. No audio leaves the browser.
    await page.addInitScript(() => {
      let attempts = 0;
      navigator.mediaDevices.getUserMedia = async () => {
        if (++attempts === 1) throw new DOMException("Permission denied", "NotAllowedError");
        const context = new AudioContext();
        const destination = context.createMediaStreamDestination();
        const oscillator = context.createOscillator();
        oscillator.connect(destination);
        oscillator.start();
        return destination.stream;
      };
    });
    const requests = [];
    let polls = 0;
    const wave = Buffer.from("UklGRiwAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YQgAAACAgICAgICAgA==", "base64");
    await page.route("**/api/**", async route => {
      const request = route.request();
      const url = new URL(request.url());
      const job = { jobId: "abc123", state: "SYNTHESIS_JOB_STATE_QUEUED", audioReady: false, progressPercent: 0 };
      if (request.method() === "POST" && url.pathname === "/api/clone-jobs") {
        requests.push(request.postDataJSON());
        if (requests.length === 1) return route.fulfill({ status: 400, json: { error: "Please try again." } });
        return route.fulfill({ json: job });
      }
      if (url.pathname === "/api/clone-jobs/abc123") {
        if (++polls === 1) {
          return route.fulfill({ json: { ...job, state: "SYNTHESIS_JOB_STATE_RUNNING", progressPercent: 0.4 } });
        }
        return route.fulfill({ json: { ...job, state: "SYNTHESIS_JOB_STATE_SUCCEEDED", audioReady: true, progressPercent: 1 } });
      }
      if (url.pathname + url.search === "/api/clone-jobs/abc123/audio?renderPreset=alice") {
        return route.fulfill({
          contentType: "audio/wav", body: wave,
          headers: { "Content-Disposition": 'attachment; filename="alice-in-your-voice.wav"' },
        });
      }
      errors.push("Unexpected request " + request.url());
      return route.abort();
    });
    await page.goto(demo.url());
    const record = page.locator("#record-toggle");
    const generate = page.locator("#generate-voice");
    const preset = page.locator("#render-preset");
    const delivery = page.getByLabel("Reading style", { exact: true });
    assert(await delivery.inputValue() === "natural", "Natural delivery by default");
    const sample = page.locator("#sample-text");
    const hint = page.locator("#record-hint");
    assert((await hint.innerText()).includes("Read this passage as if you were telling a bedtime story to someone you love."),
      "Show the bedtime story instruction");
    assert((await sample.innerText()).endsWith("“It’s me! I’ve come to return your bowl.”"), "Show the complete story");
    assert(await record.getAttribute("aria-describedby") === "record-hint", "Describe the recording button");
    const recorded = page.locator("#recorded-audio");
    const generated = page.locator("#generated-audio");
    const download = page.getByRole("link", { name: "Download WAV" });
    assert(await generate.isDisabled(), "Generate needs a sample");
    assert(await recorded.isHidden() && await generated.isHidden(), "Empty players should be hidden");
    const desktop = { width: 1280, height: 800 };
    await page.setViewportSize(desktop);
    // Resizing after scrolling on a phone can retain a scroll offset on desktop.
    const documentTop = () => generate.evaluate(button => button.getBoundingClientRect().top + window.scrollY);
    const actionPosition = await documentTop();
    for (const width of [1280, 1024, 375, 320]) {
      await page.setViewportSize({ width, height: 800 });
      const button = await record.boundingBox();
      const passage = await preset.boundingBox();
      const paragraph = await sample.boundingBox();
      assert(button.width >= Math.min(240, width * 0.60) - 1 && button.height === button.width, "Large round record button");
      assert(paragraph.y + paragraph.height <= 800, "Sample should fit above the fold");
      assert(width > 800 ? passage.x > button.x + button.width : passage.y > paragraph.y + paragraph.height,
        "Desktop columns should stack on phones");
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "Page overflow");
    }
    await record.click();
    await page.getByText(/microphone access/i).waitFor();
    assert(await generate.isDisabled(), "Denied recording should not enable generation");
    await record.click();
    await page.getByRole("button", { name: "Stop", exact: true }).waitFor();
    await page.locator("#recording-time").getByText(/0:01/).waitFor();
    await record.click();
    await recorded.waitFor();
    assert(!requests.length && await generate.isEnabled(), "Recording alone should stay local");
    await page.setViewportSize(desktop);
    assert(await documentTop() === actionPosition, "Sample playback should not shift Generate");
    await preset.selectOption("woods");
    assert((await page.locator("#render-text").innerText()).includes("Whose woods"), "Poem preview");
    await preset.selectOption("alice");
    assert((await page.locator("#render-text").innerText()).includes("Alice was beginning"), "Story preview");
    await generate.click();
    await page.getByText("Please try again.").waitFor();
    assert(await generate.isEnabled() && await recorded.isVisible(), "Retry with the same sample");
    await delivery.selectOption("wonder");
    assert(!(await page.locator("#render-text").innerText()).includes("<|"), "The preview keeps the original words");
    await generate.click();
    await page.locator('#generation-progress[value="0.4"]').waitFor();
    assert(await record.isDisabled() && await preset.isDisabled() && await generate.isDisabled(), "Busy controls");
    assert(await delivery.isDisabled(), "The style stays fixed while the reading is generated");
    await generated.waitFor();
    assert(requests.length === 2 && requests.every(body => body.renderPreset === "alice" && body.audioBase64.length),
      "Expected the recorded audio and the selected story");
    assert(requests[0].delivery === "natural" && requests[1].delivery === "wonder", "Send the selected style");
    assert(await page.locator("#generation-progress").isHidden(), "Progress should clear");
    assert(await documentTop() === actionPosition, "Reading playback should not shift Generate");
    await page.setViewportSize({ width: 320, height: 800 });
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "Player overflow");
    const downloadEvent = page.waitForEvent("download");
    await download.click();
    const file = await downloadEvent;
    assert(file.suggestedFilename() === "alice-in-your-voice.wav" && !await file.failure(), "Download should succeed");
    const chunks = [];
    for await (const chunk of await file.createReadStream()) chunks.push(chunk);
    assert(Buffer.concat(chunks).equals(wave), "The download must match the response");
    await file.delete();
    await record.click();
    await page.getByRole("button", { name: "Stop", exact: true }).waitFor();
    assert(await generate.isDisabled() && await recorded.isHidden() && await generated.isHidden() && await download.isHidden(),
      "A new recording should clear previous playback");
    assert(!errors.length, errors.join(", "));
    return "Desktop and mobile recording, retry, generation and WAV download passed";
  } finally {
    await page.close();
  }
}
