import { useEffect, useId, useRef, useState } from 'react'
import { cardVideoFile, fetchCardSongs, fetchCardVideo, removeCardSong, startCardVideo, uploadCardSong } from './api'
import type { CardSongs } from './api'

interface CardVideoMakerProps {
  // The saved card to use: on Make your own card it is saved first, so the video shows the card on the page.
  // Null when it could not be saved (the maker says why).
  getCardId: () => Promise<number | null>
  // The name of the downloaded file, without its ending.
  fileName: string
  // Called when a video is ready (it is then on My cards).
  onMade?: () => void
}

// How often to ask whether the video is ready.
const POLL_MILLISECONDS = 2000
const lengths = [
  { seconds: 30, label: 'The first 30 seconds' },
  { seconds: 60, label: 'The first minute' },
  { seconds: 600, label: 'The whole song (up to 10 minutes)' },
]

// Make a video with music (the owner's request, 2026-12-22): a verse card and a song put together as an MP4, on
// Make your own card and on My cards. The song is one of the member's own, uploaded here, or any published song of
// the Christian media. The video is made on the server (card_videos.py), then played here and downloaded.
function CardVideoMaker({ getCardId, fileName, onMade }: CardVideoMakerProps) {
  const [songs, setSongs] = useState<CardSongs>({ own: [], site: [] })
  const [songId, setSongId] = useState('')
  const [seconds, setSeconds] = useState(60)
  const [isUploading, setIsUploading] = useState(false)
  const [isMaking, setIsMaking] = useState(false)
  const [videoAddress, setVideoAddress] = useState('')
  const [problem, setProblem] = useState('')
  const fileInputReference = useRef<HTMLInputElement>(null)
  const isMounted = useRef(true)
  const hintId = useId()

  useEffect(() => {
    isMounted.current = true
    fetchCardSongs()
      .then(setSongs)
      .catch((error: Error) => setProblem(error.message))
    return () => {
      isMounted.current = false
    }
  }, [])

  // The finished video is kept in the browser's memory until another replaces it or the page is left.
  useEffect(() => () => {
    if (videoAddress) {
      URL.revokeObjectURL(videoAddress)
    }
  }, [videoAddress])

  async function addOwnSong(file: File | undefined) {
    if (!file) {
      return
    }
    setProblem('')
    setIsUploading(true)
    try {
      const song = await uploadCardSong(file)
      setSongs((current) => ({ ...current, own: [song, ...current.own] }))
      setSongId(song.id)
    } catch (error) {
      setProblem((error as Error).message)
    } finally {
      setIsUploading(false)
      if (fileInputReference.current) {
        fileInputReference.current.value = ''
      }
    }
  }

  async function removeOwnSong() {
    setProblem('')
    try {
      setSongs(await removeCardSong(songId))
      setSongId('')
    } catch (error) {
      setProblem((error as Error).message)
    }
  }

  async function make() {
    setProblem('')
    if (!songId) {
      setProblem('Choose a song first.')
      return
    }
    setIsMaking(true)
    setVideoAddress('')
    try {
      const cardId = await getCardId()
      if (cardId === null) {
        throw new Error('The card could not be saved, so no video was made.')
      }
      let video = await startCardVideo(cardId, songId, seconds)
      while (video.state === 'making' && isMounted.current) {
        await new Promise((resolve) => window.setTimeout(resolve, POLL_MILLISECONDS))
        video = await fetchCardVideo(video.id)
      }
      if (video.state === 'failed') {
        throw new Error(video.problem || 'The video could not be made. Please try again.')
      }
      if (isMounted.current) {
        const file = await cardVideoFile(video.id)
        if (isMounted.current) {
          setVideoAddress(URL.createObjectURL(file))
          onMade?.()
        }
      }
    } catch (error) {
      setProblem((error as Error).message)
    } finally {
      setIsMaking(false)
    }
  }

  const isOwnSong = songs.own.some((song) => song.id === songId)

  return (
    <fieldset className="custom-card-send card-video">
      <legend>Make a video with music</legend>
      <div className="custom-card-send-fields">
        <label className="card-video-song">
          Song
          <select value={songId} disabled={isMaking} onChange={(event) => setSongId(event.target.value)}>
            <option value="">Choose a song…</option>
            {songs.own.length > 0 && (
              <optgroup label="Your songs">
                {songs.own.map((song) => (
                  <option key={song.id} value={song.id}>
                    {song.title}
                  </option>
                ))}
              </optgroup>
            )}
            {songs.site.length > 0 && (
              <optgroup label="Christian media">
                {songs.site.map((song) => (
                  <option key={song.id} value={song.id}>
                    {song.author ? `${song.title} (${song.author})` : song.title}
                  </option>
                ))}
              </optgroup>
            )}
          </select>
        </label>
        <label>
          Length
          <select value={seconds} disabled={isMaking} onChange={(event) => setSeconds(Number(event.target.value))}>
            {lengths.map((length) => (
              <option key={length.seconds} value={length.seconds}>
                {length.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="note-actions custom-card-own-picture">
        <input
          ref={fileInputReference}
          className="visually-hidden"
          type="file"
          accept=".mp3,.m4a,.wav,.mp4,audio/mpeg,audio/mp4,audio/wav,video/mp4"
          aria-label="Your own song"
          tabIndex={-1}
          disabled={isUploading || isMaking}
          onChange={(event) => void addOwnSong(event.target.files?.[0])}
        />
        <button
          type="button"
          className="secondary-button"
          aria-describedby={hintId}
          disabled={isUploading || isMaking}
          onClick={() => fileInputReference.current?.click()}
        >
          {isUploading ? 'Uploading…' : 'Use your own song…'}
        </button>
        {isOwnSong && (
          <button type="button" className="secondary-button" disabled={isMaking} onClick={() => void removeOwnSong()}>
            Remove this song
          </button>
        )}
        <button
          type="button"
          className="primary-button"
          disabled={isMaking || isUploading}
          onClick={() => void make()}
        >
          {isMaking ? 'Making the video…' : 'Make the video'}
        </button>
        <p id={hintId} className="field-hint">
          Your own song can be an MP3, M4A, WAV or MP4 up to 50 MB. It is kept for your next videos and shown only to
          you. Use only music you have the right to share.
        </p>
      </div>
      {isMaking && (
        <p role="status">The video is being made. A whole song can take a minute or more; please keep this page open.</p>
      )}
      {videoAddress && (
        <div className="card-video-result">
          <video src={videoAddress} controls playsInline aria-label="Your card with music" />
          <div className="note-actions">
            <a className="primary-button" href={videoAddress} download={`${fileName}.mp4`}>
              Download the video
            </a>
          </div>
          <p className="field-hint">
            It is on My cards for a month; download it to keep it longer. Another video of this card replaces it. To send
            it to someone, press Send beside this card on My cards.
          </p>
        </div>
      )}
      {problem && (
        <p className="error" role="alert">
          {problem}
        </p>
      )}
    </fieldset>
  )
}

export default CardVideoMaker
