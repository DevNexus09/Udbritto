const TARGET_BYTES = 200 * 1024
const MAX_SIDE = 1280

// Shrinks a phone photo to a JPEG of about 200 KB so uploads work on slow data.
export async function compressPhoto(file: File): Promise<Blob> {
  const img = await createImageBitmap(file)
  let scale = Math.min(1, MAX_SIDE / Math.max(img.width, img.height))
  let blob: Blob | null = null
  for (let quality = 0.8; ; quality -= 0.15) {
    const canvas = document.createElement('canvas')
    canvas.width = Math.round(img.width * scale)
    canvas.height = Math.round(img.height * scale)
    canvas.getContext('2d')!.drawImage(img, 0, 0, canvas.width, canvas.height)
    blob = await new Promise<Blob | null>((r) => canvas.toBlob(r, 'image/jpeg', quality))
    if (!blob) throw new Error('compress_failed')
    if (blob.size <= TARGET_BYTES) return blob
    if (quality < 0.4) {
      if (scale < 0.3) return blob // good enough; stop before it turns to mush
      scale *= 0.75
      quality = 0.95 // the loop subtracts 0.15 → restart at 0.8
    }
  }
}
