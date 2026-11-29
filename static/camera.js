
const liveFeed = document.getElementById("liveFeed");
const status = document.getElementById("cameraStatus");
const message = document.getElementById("message");
const refreshBtn = document.getElementById("refreshBtn");
const captureBtn = document.getElementById("captureBtn");
const captureResult = document.getElementById("captureResult");
const capturedImage = document.getElementById("capturedImage");
const downloadImage = document.getElementById("downloadImage");

// Read camera URLs from HTML data attributes.
const cameraConfig = document.getElementById("cameraConfig");

const streamUrl = cameraConfig?.dataset.stream || "";
const captureUrl = cameraConfig?.dataset.capture || "";
const relayUrl = cameraConfig?.dataset.relay || "";
const viewerToken = cameraConfig?.dataset.token || "";

let viewerSocket = null;
let currentImageUrl = null;


const loader = document.getElementById("cameraLoader");
const loaderText = document.getElementById("loaderText");

let loaderTimer = null;
let retryTimer = null;
let relayTimer = null;

// Cover the video area until the first frame has arrived.
function showLoader() {

    if (!loader) return;

    loader.hidden = false;
    loaderText.textContent = "Connecting to camera...";
    clearInterval(loaderTimer);

    const started = Date.now();

    loaderTimer = setInterval(() => {
        if (liveFeed.naturalWidth > 0) {
            clearInterval(loaderTimer);
            loader.hidden = true;
            status.textContent = "Receiving video";
            message.textContent = "Camera is streaming live.";
        } else if (Date.now() - started > 8000 &&
                   Date.now() - started < 11500) {
            loaderText.textContent =
                "Still connecting. This can take up to 20 seconds...";
        }
    }, 250);
}


// Without a relay token, show the local stream proxied by Flask.
function showLocalStream(reload) {

    if (!streamUrl || !liveFeed) {
        status.textContent = "Viewer not configured";
        return;
    }

    status.textContent = "Connecting to camera...";
    message.textContent = "Connecting to camera...";

    const showLive = () => {
        status.textContent = "Receiving video";
        message.textContent = "Camera is streaming live.";
    };

    clearTimeout(retryTimer);

    liveFeed.onload = showLive;
    liveFeed.onerror = () => {
        showLoader();
        status.textContent = "Camera disconnected";
        message.textContent = "No video yet. Retrying in 5 seconds.";
        loaderText.textContent = "Camera unavailable. Retrying...";

        clearTimeout(retryTimer);
        retryTimer = setTimeout(() => showLocalStream(true), 5000);
    };

    if (reload) {
        liveFeed.src = `${streamUrl}?t=${Date.now()}`;
    } else if (liveFeed.complete) {
        // The stream may have loaded or failed before this script ran.
        if (liveFeed.naturalWidth > 0) {
            showLive();
        } else {
            liveFeed.onerror();
        }
    }
}


function connectViewer(reload = false) {

    clearTimeout(retryTimer);

    // Try the relay first, without loading the stream set in the HTML.
    if (liveFeed && relayUrl && viewerToken) {
        liveFeed.onload = null;
        liveFeed.onerror = null;
        liveFeed.removeAttribute("src");
    }

    if (liveFeed && (reload || !liveFeed.naturalWidth)) {
        showLoader();
    } else if (loader) {
        loader.hidden = true;
    }

    if (!relayUrl || !viewerToken || !liveFeed) {
        showLocalStream(reload);
        return;
    }

    if (viewerSocket) {
        // A deliberate reconnect must not report the old socket as lost.
        viewerSocket.onclose = null;
        viewerSocket.close();
    }

    const socketUrl =
        `${relayUrl}?token=${encodeURIComponent(viewerToken)}`;

    viewerSocket = new WebSocket(socketUrl);
    viewerSocket.binaryType = "blob";

    status.textContent = "Connecting to camera...";

    viewerSocket.onopen = () => {
        console.log("Cloudflare viewer connected");
        status.textContent = "Connected - waiting for video";
    };

    // Never fall back to the direct stream here: pulling video straight from
    // the camera stops it sending to the relay.
    clearTimeout(relayTimer);
    relayTimer = setTimeout(() => {
        loaderText.textContent =
            "No video from the camera. Check it is powered, or restart it.";
    }, 12000);

    viewerSocket.onmessage = (event) => {

        clearTimeout(relayTimer);

        const blob = event.data instanceof Blob
            ? event.data
            : new Blob([event.data], { type: "image/jpeg" });

        if (blob.size < 32) return;

        const imageUrl = URL.createObjectURL(blob);
        const previousUrl = currentImageUrl;

        currentImageUrl = imageUrl;

        liveFeed.onload = () => {
            if (previousUrl) {
                URL.revokeObjectURL(previousUrl);
            }

            status.textContent = "Receiving video";
            message.textContent = "Camera is streaming live.";
        };

        liveFeed.src = imageUrl;
    };

    viewerSocket.onclose = () => {
        status.textContent = "Camera disconnected";
        console.log("Cloudflare viewer disconnected");
    };

    viewerSocket.onerror = (error) => {
        status.textContent = "Connection problem";
        console.error("Viewer WebSocket error:", error);
    };
}

console.log("[AgriSense camera] page loaded");
console.log("[AgriSense camera] stream URL:", streamUrl);
console.log("[AgriSense camera] capture URL:", captureUrl);

if (liveFeed) {
    connectViewer();
}

refreshBtn?.addEventListener("click", () => {
    status.textContent = "Reconnecting...";
    message.textContent = "Reconnecting to camera...";

    connectViewer(true);
});

captureBtn?.addEventListener("click", async () => {
    // With the relay, save the frame that is on screen.
    if (relayUrl && viewerToken) {
        if (!currentImageUrl) {
            message.textContent = "Wait for the video, then capture.";
            return;
        }

        const frame = await (await fetch(currentImageUrl)).blob();
        const savedUrl = URL.createObjectURL(frame);

        capturedImage.src = savedUrl;
        downloadImage.href = savedUrl;
        captureResult.hidden = false;
        message.textContent = "Image captured successfully.";
        return;
    }

    if (!captureUrl) {
        message.textContent = "Camera capture is not configured.";
        return;
    }

    captureBtn.disabled = true;
    message.textContent = "Capturing image...";
    console.log("[AgriSense camera] capture start:", captureUrl);

    try {
        const response = await fetch(captureUrl, {
            cache: "no-store"
        });

        const contentType = response.headers.get("content-type") || "";
        console.log("[AgriSense camera] capture HTTP status:", response.status);
        console.log("[AgriSense camera] capture content-type:", contentType);

        if (!response.ok) {
            const errorText = await response.text();
            console.error("[AgriSense camera] capture failed body:", errorText);

            let detail = `HTTP ${response.status}`;
            try {
                const errorJson = JSON.parse(errorText);
                detail = errorJson.error || errorJson.message || detail;
                console.error("[AgriSense camera] capture JSON:", errorJson);
            } catch (parseError) {
                console.error("[AgriSense camera] capture body was not JSON");
            }

            throw new Error(detail);
        }

        const blob = await response.blob();
        console.log("[AgriSense camera] capture blob type:", blob.type);
        console.log("[AgriSense camera] capture blob size:", blob.size);

        const isJpeg = blob.type.startsWith("image/") || blob.type === "application/octet-stream";
        if (!isJpeg || blob.size < 32) {
            const preview = await blob.text();
            console.error("[AgriSense camera] capture not an image. Preview:", preview.slice(0, 300));
            throw new Error("Camera did not return an image");
        }

        const imageUrl = URL.createObjectURL(blob);

        capturedImage.src = imageUrl;
        downloadImage.href = imageUrl;
        captureResult.hidden = false;

        message.textContent = "Image captured successfully.";
        console.log("[AgriSense camera] capture success");
    } catch (error) {
        console.error("[AgriSense camera] capture exception:", error);
        message.textContent = `Capture failed: ${error.message}`;
    } finally {
        captureBtn.disabled = false;
    }
});
