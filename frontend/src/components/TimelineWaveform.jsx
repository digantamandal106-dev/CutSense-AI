import { useEffect, useRef, useState } from 'react'
import WaveSurfer from 'wavesurfer.js'
import RegionsPlugin from 'wavesurfer.js/dist/plugins/regions.esm.js'
import TimelinePlugin from 'wavesurfer.js/dist/plugins/timeline.esm.js'

const REGION_COLORS = {
  KEEP: 'rgba(34, 197, 94, 0.28)',
  DELETE: 'rgba(239, 68, 68, 0.30)',
  REVIEW: 'rgba(234, 179, 8, 0.32)',
}

const ACTIVE_REGION_COLORS = {
  KEEP: 'rgba(34, 197, 94, 0.50)',
  DELETE: 'rgba(239, 68, 68, 0.52)',
  REVIEW: 'rgba(234, 179, 8, 0.54)',
}

const ACTIVE_OUTLINES = {
  KEEP: '2px solid #4ade80',
  DELETE: '2px solid #f87171',
  REVIEW: '2px solid #fbbf24',
}

function getRegionColor(decision, isActive) {
  const palette = isActive ? ACTIVE_REGION_COLORS : REGION_COLORS
  return palette[decision] ?? palette.REVIEW
}

function TimelineWaveform({
  audioUrl,
  segments,
  activeSegmentId,
  zoom,
  playerRef,
  onReady,
  onTimeUpdate,
  onPlayChange,
  onSeeking,
  onSelectSegment,
  onError,
}) {
  const waveformContainerRef = useRef(null)
  const timelineContainerRef = useRef(null)
  const regionsPluginRef = useRef(null)
  const regionMapRef = useRef(new Map())
  const segmentDecisionRef = useRef(new Map())
  const isReadyRef = useRef(false)
  const zoomRef = useRef(zoom)

  const [isReady, setIsReady] = useState(false)
  const [loading, setLoading] = useState(true)
  const [waveformError, setWaveformError] = useState('')

  const callbacksRef = useRef({
    onReady,
    onTimeUpdate,
    onPlayChange,
    onSeeking,
    onSelectSegment,
    onError,
  })

  useEffect(() => {
    callbacksRef.current = {
      onReady,
      onTimeUpdate,
      onPlayChange,
      onSeeking,
      onSelectSegment,
      onError,
    }
  }, [onReady, onTimeUpdate, onPlayChange, onSeeking, onSelectSegment, onError])

  useEffect(() => {
    zoomRef.current = zoom
  }, [zoom])

  // Initialize WaveSurfer strictly per audioUrl with StrictMode-safe cleanup.
  useEffect(() => {
    const container = waveformContainerRef.current
    const timelineEl = timelineContainerRef.current
    if (!container || !timelineEl || !audioUrl) {
      return undefined
    }

    let destroyed = false
    const regionMap = regionMapRef.current
    const regionsPlugin = RegionsPlugin.create()
    const timelinePlugin = TimelinePlugin.create({
      container: timelineEl,
      height: 22,
      style: {
        fontSize: '11px',
        color: '#8f99ad',
      },
    })

    regionsPluginRef.current = regionsPlugin
    regionMap.clear()
    isReadyRef.current = false

    const ws = WaveSurfer.create({
      container,
      url: audioUrl,
      height: 112,
      waveColor: '#566482',
      progressColor: '#60a5fa',
      cursorColor: '#f8fafc',
      cursorWidth: 2,
      barWidth: 2,
      barGap: 1,
      barRadius: 2,
      normalize: true,
      autoScroll: true,
      autoCenter: false,
      plugins: [regionsPlugin, timelinePlugin],
    })

    if (playerRef) {
      playerRef.current = ws
    }

    const handleReady = (duration) => {
      if (destroyed) {
        return
      }
      isReadyRef.current = true
      setIsReady(true)
      setLoading(false)
      setWaveformError('')
      try {
        ws.zoom(zoomRef.current)
      } catch {
        // Ignore zoom errors if audio decoded with zero length.
      }
      callbacksRef.current.onReady?.(duration)
    }

    const handleTime = (time) => {
      if (!destroyed) {
        callbacksRef.current.onTimeUpdate?.(time)
      }
    }

    const handleSeek = (time) => {
      if (!destroyed) {
        callbacksRef.current.onSeeking?.(time)
      }
    }

    const handlePlay = () => {
      if (!destroyed) {
        callbacksRef.current.onPlayChange?.(true)
      }
    }

    const handlePause = () => {
      if (!destroyed) {
        callbacksRef.current.onPlayChange?.(false)
      }
    }

    const handleFinish = () => {
      if (!destroyed) {
        callbacksRef.current.onPlayChange?.(false)
        callbacksRef.current.onSeeking?.(ws.getDuration())
      }
    }

    const handleError = (err) => {
      if (destroyed) {
        return
      }
      const message =
        err instanceof Error ? err.message : 'Unable to load audio waveform.'
      setLoading(false)
      setIsReady(false)
      setWaveformError(message)
      callbacksRef.current.onError?.(message)
    }

    regionsPlugin.on('region-clicked', (region, event) => {
      event?.stopPropagation?.()
      if (destroyed) {
        return
      }
      const segId = Number(region.id)
      const duration = ws.getDuration() || 0
      if (duration > 0) {
        ws.setTime(region.start)
      }
      callbacksRef.current.onSeeking?.(region.start)
      callbacksRef.current.onSelectSegment?.(segId, region.start)
    })

    ws.on('ready', handleReady)
    ws.on('audioprocess', handleTime)
    ws.on('timeupdate', handleTime)
    ws.on('seeking', handleSeek)
    ws.on('interaction', handleSeek)
    ws.on('play', handlePlay)
    ws.on('pause', handlePause)
    ws.on('finish', handleFinish)
    ws.on('error', handleError)

    return () => {
      destroyed = true
      isReadyRef.current = false
      regionsPluginRef.current = null
      regionMap.clear()
      if (playerRef) {
        playerRef.current = null
      }
      ws.destroy()
    }
  }, [audioUrl, playerRef])

  // Apply zoom only after WaveSurfer finishes decoding.
  useEffect(() => {
    const ws = playerRef?.current
    if (!ws || !isReady || !isReadyRef.current) {
      return
    }
    try {
      ws.zoom(zoom)
    } catch {
      // Ignore zoom calls before audio buffer is fully available.
    }
  }, [zoom, isReady, playerRef])

  // Rebuild non-editable visual regions when segments change (never reloads audio).
  useEffect(() => {
    const regionsPlugin = regionsPluginRef.current
    if (!regionsPlugin || !isReady) {
      return
    }

    regionsPlugin.clearRegions()
    regionMapRef.current.clear()
    segmentDecisionRef.current.clear()

    for (const seg of segments) {
      const idStr = String(seg.id)
      segmentDecisionRef.current.set(idStr, seg.decision)

      const region = regionsPlugin.addRegion({
        id: idStr,
        start: seg.start,
        end: seg.end,
        drag: false,
        resize: false,
        color: getRegionColor(seg.decision, false),
      })

      if (region?.element) {
        region.element.style.cursor = 'pointer'
        region.element.style.boxSizing = 'border-box'
        region.element.style.outlineOffset = '-2px'
        region.element.title = `#${seg.id} · ${seg.decision} (${seg.start.toFixed(2)}s - ${seg.end.toFixed(2)}s)`
      }

      regionMapRef.current.set(idStr, region)
    }
  }, [segments, isReady])

  // Update active region color/outline in place without tearing down regions or audio.
  useEffect(() => {
    if (!isReady) {
      return
    }
    const activeStr = activeSegmentId != null ? String(activeSegmentId) : ''
    for (const [idStr, region] of regionMapRef.current.entries()) {
      const decision = segmentDecisionRef.current.get(idStr) ?? 'REVIEW'
      const isActive = idStr === activeStr
      if (typeof region.setOptions === 'function') {
        region.setOptions({ color: getRegionColor(decision, isActive) })
      }
      if (region.element) {
        region.element.style.outline = isActive
          ? ACTIVE_OUTLINES[decision] ?? ACTIVE_OUTLINES.REVIEW
          : 'none'
        region.element.style.outlineOffset = '-2px'
      }
    }
  }, [activeSegmentId, segments, isReady])

  return (
    <div className="cs-waveform-shell">
      {loading && (
        <div className="cs-waveform-status" role="status">
          Loading audio waveform from local server…
        </div>
      )}
      {waveformError && (
        <div className="cs-banner cs-banner-error" role="alert">
          {waveformError}
        </div>
      )}
      <div className="cs-waveform-scroll">
        <div ref={timelineContainerRef} className="cs-timeline-ruler" />
        <div ref={waveformContainerRef} className="cs-waveform-track" />
      </div>
    </div>
  )
}

export default TimelineWaveform
