# Cloud capability check

1. Tools: python3 3.11.18; pip install -U yt-dlp pillow OK (yt-dlp 2026.11.23); ffmpeg 6.1.1 present; filters drawtext, overlay, boxblur all present.
2. Stream sites: FAILED. Twitch and Kick both: `Tunnel connection failed: 403 Forbidden (agent proxy: no rule or network setting allows this host)`. Clip download not attempted (no URL list).
3. Fonts: DejaVu, Liberation, Noto Color Emoji present; apt-get install fonts-noto-color-emoji fonts-dejavu-core: already newest version.
4. Git push to main: OK.
5. Buffer: get_account OK; channel: ysclipzzz (tiktok, connected). Rate limits remaining: 148/900s, 594/~23.6h, 994/~30d.

## Summary
- Tools: worked
- Stream-site network (Twitch/Kick via yt-dlp): FAILED, 403 from agent proxy "no rule or network setting allows this host" (environment network allowlist needs twitch/kick hosts)
- Fonts: worked
- Git push: worked
- Buffer connector: worked (1 channel: ysclipzzz/tiktok); create_post not called
