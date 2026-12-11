import posthog from "posthog-js";

const key = import.meta.env.VITE_POSTHOG_KEY;

// Query strings, hashes and path IDs here carry emails, auth tokens and scan/user IDs.
function scrubUrl(value: string): string {
    return value
        .split(/[?#]/)[0]
        .replace(/\/(welcome|pre-profile|finding-your-data|invite\/loading)\/[^/]+/, "/$1/:id")
        .replace(/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi, ":id");
}

function scrub(props: Record<string, unknown>) {
    for (const [name, value] of Object.entries(props)) {
        if (name === "title" || name.endsWith("_title")) delete props[name];
        else if (typeof value === "string" && /url|pathname|referrer/i.test(name)) props[name] = scrubUrl(value);
        else if (value && typeof value === "object") scrub(value as Record<string, unknown>);
    }
}

// Error messages and stack frames are free text, so mask anything that looks personal.
function scrubError(node: object) {
    for (const [name, value] of Object.entries(node)) {
        if (typeof value === "string") {
            (node as Record<string, unknown>)[name] = value
                .replace(/[?#][\w%.\[\]-]+=[^\s'"]*/g, "")
                .replace(/[\w.+-]+(@|%40)[\w-]+(\.[\w-]+)+/gi, ":email")
                .replace(/eyJ[\w-]+\.[\w-]+\.[\w-]+/g, ":token")
                .replace(/\/(welcome|pre-profile|finding-your-data|invite\/loading)\/[^/\s'"]+/g, "/$1/:id")
                .replace(/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi, ":id")
                .replace(/(\+1[ .-]?)?\(?\b\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}\b/g, ":phone");
        } else if (value && typeof value === "object") {
            scrubError(value);
        }
    }
}

// The landing page's QR code passes the desktop visitor's ID, so both devices count as one person.
function handoffId(): string | undefined {
    const id = new URLSearchParams(window.location.search).get("ph_id");
    if (!id || !/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(id)) return;
    // Bootstrapping would overwrite someone already signed in on this phone.
    if (decodeURIComponent(document.cookie).includes('"$user_state":"identified"')) return;
    return id;
}

export function initAnalytics() {
    if (!key) return;
    const distinctID = handoffId();
    posthog.init(key, {
        bootstrap: distinctID ? { distinctID } : undefined,
        api_host: "https://us.i.posthog.com",
        capture_pageview: "history_change",
        // The app renders people's personal data, so nothing is read from the DOM.
        autocapture: false,
        disable_session_recording: true,
        capture_heatmaps: false,
        capture_dead_clicks: false,
        capture_exceptions: true,
        capture_performance: false,
        // The flags request skips before_send and would send the raw first-visit URL.
        advanced_disable_flags: true,
        // These apply to what the SDK stores in the cookie shared with vanyshr.com.
        disable_capture_url_hashes: true,
        mask_personal_data_properties: true,
        custom_personal_data_properties: ["email", "profile_id", "token", "code", "next"],
        before_send: (event) => {
            if (event) {
                scrub(event.properties);
                const errors = event.properties.$exception_list;
                if (errors) scrubError(errors);
                if (event.$set) scrub(event.$set);
                if (event.$set_once) scrub(event.$set_once);
            }
            return event;
        },
    });
}

export function track(event: string, props?: Record<string, string>) {
    if (key) posthog.capture(event, props);
}

/** Pass the auth user ID only, never an email or name. */
export function identifyUser(userId: string) {
    if (key) posthog.identify(userId);
}
