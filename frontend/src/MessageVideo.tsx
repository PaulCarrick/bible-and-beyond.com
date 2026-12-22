import { messageVideoAddress } from './api'

// The video of a notice, played in place under its words (card_videos.py; the owner's request, 2026-12-22).
function MessageVideo({ video }: { video: string }) {
  return (
    <video
      className="member-message-video"
      src={messageVideoAddress(video, 'file')}
      poster={messageVideoAddress(video, 'picture')}
      controls
      playsInline
      preload="none"
      aria-label="The video in this message"
    />
  )
}

export default MessageVideo
