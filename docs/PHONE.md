# Phone link

Talk to the companion from your phone while your PC does the thinking (local model or Claude).

## Connect
1. Right-click her on the PC → **Connect your phone...** (this turns the phone link on).
2. On the phone, on the same Wi-Fi, open the address shown (e.g. `http://192.168.1.20:8765`) in Chrome.
3. Type the 6-digit code. Optional: Chrome menu → **Add to Home screen**.

Windows may ask once whether Python / the app may use the network on **private** networks: allow it for private only.

Away from home (mobile data, another Wi-Fi): install [Tailscale](https://tailscale.com) on the PC and the phone and sign in with the same account. The Connect window then shows the PC's Tailscale address. **Make a secure link** sets up Tailscale's private HTTPS address (needs MagicDNS and HTTPS certificates on in the Tailscale admin page); with it the phone's 🎤 works. Only your own devices can open it. Don't forward the port on your router.

## What it does
- Chat with her; her picture changes with what she's doing; replies can be read aloud.
- PC requests run on the PC (say "on my PC" to be explicit): open apps, play music, reminders, PC health, Steam...
- Phone requests come back as **buttons you tap**: WhatsApp with your message written (you pick the chat and tap Send), YouTube videos, Maps directions, calls, opening apps like Spotify or Instagram.
- Voice input with the phone's own speech recognition needs a secure (HTTPS) link; until then, use your keyboard's microphone.

## Safety
- Off until you turn it on. Each phone pairs once with a single-use code (10 minutes, 5 tries) and then has its own random key.
- A paired phone can only ask for what the Telegram link allows plus opening apps/sites on the PC. Commands that need approval still need your click at the PC.
- "Forget connected phones" / "Turn phone link off" are in the same window.
- Settings: `phone_link`, `phone_port` (8765).
