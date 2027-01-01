// Shared helpers for KYC: webcam, a short recorded burst for the liveness
// check, and calls to the /kyc API. Needs auth.js (API_BASE, getToken).
//
// Liveness is decided on the server: the student blinks while ~3 seconds
// of frames are recorded, and the server checks that the eyes closed and
// opened and that the same single face stayed in view.

const KycCamera = (function () {
    let stream = null;

    async function start(video) {
        stop();
        stream = await navigator.mediaDevices.getUserMedia({
            video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: "user" },
            audio: false
        });
        video.srcObject = stream;
        await video.play().catch(function () {});
        // Wait until the first frame has real dimensions
        for (let i = 0; i < 50 && !video.videoWidth; i++) {
            await new Promise(function (r) { setTimeout(r, 100); });
        }
        return stream;
    }

    function stop() {
        if (stream) {
            stream.getTracks().forEach(function (t) { t.stop(); });
            stream = null;
        }
    }

    function isOn() {
        return !!stream;
    }

    function grab(video, width) {
        const canvas = document.createElement("canvas");
        const scale = width / video.videoWidth;
        canvas.width = width;
        canvas.height = Math.round(video.videoHeight * scale);
        canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
        return new Promise(function (resolve) {
            canvas.toBlob(resolve, "image/jpeg", 0.85);
        });
    }

    // Records `count` frames, `intervalMs` apart. onTick(i, count) after each one.
    async function recordBurst(video, options) {
        const count = (options && options.count) || 15;
        const interval = (options && options.intervalMs) || 200;
        const onTick = (options && options.onTick) || function () {};
        if (!video.videoWidth) throw new Error("The camera is not ready yet");
        const frames = [];
        for (let i = 0; i < count; i++) {
            frames.push(await grab(video, Math.min(640, video.videoWidth)));
            onTick(i + 1, count);
            await new Promise(function (r) { setTimeout(r, interval); });
        }
        return frames;
    }

    // 3-2-1 countdown text, then records while asking the student to blink.
    async function recordWithPrompt(video, prompt) {
        for (let n = 3; n > 0; n--) {
            prompt("Look at the camera… " + n);
            await new Promise(function (r) { setTimeout(r, 700); });
        }
        return recordBurst(video, {
            onTick: function (i, total) {
                prompt("Recording — blink 2 or 3 times now  (" + Math.round(100 * i / total) + "%)");
            }
        });
    }

    return { start: start, stop: stop, isOn: isOn, recordWithPrompt: recordWithPrompt };
})();


const KycApi = (function () {
    async function request(method, path, form) {
        const r = await fetch(API_BASE + path, {
            method: method,
            headers: { "Authorization": "Bearer " + getToken() },
            body: form
        });
        let body = null;
        try { body = await r.json(); } catch (e) { body = null; }
        if (!r.ok) {
            let detail = body && body.detail;
            if (Array.isArray(detail)) detail = detail.map(function (d) { return d.msg; }).join("; ");
            if (r.status === 429) detail = "Too many attempts. Please wait a minute and try again.";
            const error = new Error(detail || ("Request failed (" + r.status + ")"));
            error.status = r.status;
            throw error;
        }
        return body;
    }

    function status() {
        return request("GET", "/kyc/status");
    }

    function submit(fullName, idNumber, idFile, frames) {
        const form = new FormData();
        form.append("full_name", fullName);
        if (idNumber) form.append("id_number", idNumber);
        form.append("id_document", idFile);
        frames.forEach(function (f, i) { form.append("frames", f, "frame" + i + ".jpg"); });
        return request("POST", "/kyc/submit", form);
    }

    function faceCheck(frames, examId) {
        const form = new FormData();
        frames.forEach(function (f, i) { form.append("frames", f, "frame" + i + ".jpg"); });
        if (examId) form.append("exam_id", String(examId));
        return request("POST", "/kyc/face-check", form);
    }

    return { request: request, status: status, submit: submit, faceCheck: faceCheck };
})();
