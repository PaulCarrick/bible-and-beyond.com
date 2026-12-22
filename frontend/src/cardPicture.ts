// The longest side of the picture sent; a card is at most 1,350 pixels on a side (message_cards.py).
const LONGEST_SIDE = 2000
// The API takes at most 1 MB (nginx), so a busy photo is made a little smaller until it fits.
const MOST_BYTES = 1_000_000

async function readPicture(file: File): Promise<{ source: CanvasImageSource; width: number; height: number }> {
  try {
    const bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' })
    return { source: bitmap, width: bitmap.width, height: bitmap.height }
  } catch {
    // A browser without createImageBitmap's options, or a picture it cannot read that way.
    const image = new Image()
    const address = URL.createObjectURL(file)
    try {
      image.src = address
      await image.decode()
    } catch {
      throw new Error(
        'This browser cannot read that file as a picture. Please choose a JPEG, PNG or WebP picture (an iPhone photo in HEIC format can be used in Safari).',
      )
    } finally {
      URL.revokeObjectURL(address)
    }
    return { source: image, width: image.naturalWidth, height: image.naturalHeight }
  }
}

// A picture chosen for the background of a card (CustomCardMaker.tsx), ready to send: the whole picture as a JPEG,
// upright, under the API's 1 MB limit whatever the size of the photo. Drawing it afresh leaves out what the file
// said about it (such as where it was taken); the server does the same again (card_pictures.py).
export async function cardPicture(file: File): Promise<Blob> {
  const { source, width, height } = await readPicture(file)
  const canvas = document.createElement('canvas')
  const context = canvas.getContext('2d')
  if (!context) {
    throw new Error('This browser cannot prepare the picture.')
  }
  for (let side = LONGEST_SIDE; side >= 1000; side -= 250) {
    const scale = Math.min(1, side / Math.max(width, height))
    canvas.width = Math.max(1, Math.round(width * scale))
    canvas.height = Math.max(1, Math.round(height * scale))
    context.fillStyle = '#fff'
    context.fillRect(0, 0, canvas.width, canvas.height)
    context.drawImage(source, 0, 0, canvas.width, canvas.height)
    for (const quality of [0.88, 0.75]) {
      const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/jpeg', quality))
      if (blob && blob.size <= MOST_BYTES) {
        return blob
      }
    }
  }
  throw new Error('The picture could not be prepared. Please choose another one.')
}
