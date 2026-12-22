import { useState } from 'react'
import { cardVideoFile, deleteCardVideo, messageVideoAddress } from './api'
import type { SavedCardVideo } from './api'

interface MyCardVideosProps {
  videos: SavedCardVideo[]
  onChange: (videos: SavedCardVideo[]) => void
}

function dayOf(moment: string): string {
  return new Date(moment).toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
}

// The member's card videos on My cards (the owner's request, 2026-12-22): each is kept for a month (card_videos.py), to
// play, download, or use in a group's emails and notices on the admin site.
function MyCardVideos({ videos, onChange }: MyCardVideosProps) {
  const [confirmingId, setConfirmingId] = useState('')
  const [problem, setProblem] = useState('')

  async function download(video: SavedCardVideo) {
    setProblem('')
    try {
      const address = URL.createObjectURL(await cardVideoFile(video.id))
      const link = document.createElement('a')
      link.href = address
      link.download = `${video.title.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'my-card'}.mp4`
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(address), 10000)
    } catch (error) {
      setProblem((error as Error).message)
    }
  }

  async function remove(video: SavedCardVideo) {
    setProblem('')
    try {
      onChange(await deleteCardVideo(video.id))
      setConfirmingId('')
    } catch (error) {
      setProblem((error as Error).message)
    }
  }

  return (
    <section aria-labelledby="my-card-videos-heading">
      <h2 id="my-card-videos-heading">My videos</h2>
      <p>
        Each video is kept for a month. One used in an email or a notice is kept for a month after it goes out, and
        plays for anyone who has its link.
      </p>
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
      <ul className="my-cards-list">
        {videos.map((video) => (
          <li key={`${video.id} ${video.created_at}`} className="my-card">
            <video
              src={messageVideoAddress(video.id, 'file')}
              poster={messageVideoAddress(video.id, 'picture')}
              controls
              playsInline
              preload="none"
              aria-label={`Video: ${video.title}`}
            />
            <div className="my-card-details">
              <p className="my-card-caption">{video.title}</p>
              <p className="field-hint">
                {video.song && `Music: ${video.song}. `}Made {dayOf(video.created_at)}, kept until {dayOf(video.keep_until)}.
              </p>
              <div className="note-actions">
                <button type="button" className="secondary-button" onClick={() => void download(video)}>
                  Download
                </button>
                <button type="button" className="secondary-button" onClick={() => setConfirmingId(video.id)}>
                  Delete
                </button>
              </div>
              {confirmingId === video.id && (
                <p className="my-card-confirm">
                  Delete this video? It will no longer play in any email or notice it is in.{' '}
                  <button type="button" className="secondary-button small-button danger-button" onClick={() => void remove(video)}>
                    Yes, delete it
                  </button>{' '}
                  <button type="button" className="secondary-button small-button" onClick={() => setConfirmingId('')}>
                    Cancel
                  </button>
                </p>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}

export default MyCardVideos
