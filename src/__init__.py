import os

# google-genai 3.x calls the Gemini API's v1 endpoint by default, but the
# "-latest" model aliases we use (gemini-flash-latest, gemini-flash-lite-latest)
# only exist on v1beta. Default to v1beta unless the environment says otherwise.
os.environ.setdefault("GOOGLE_GENAI_API_VERSION", "v1beta")
