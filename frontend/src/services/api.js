const API_BASE_URL = 'http://127.0.0.1:8000'

async function parseErrorMessage(response, fallback) {
  try {
    const data = await response.json()
    if (typeof data?.detail === 'string' && data.detail.trim()) {
      return data.detail
    }
  } catch {
    // Fall back to generic status message when response body is not JSON.
  }
  return `${fallback} (HTTP ${response.status})`
}

export async function checkHealth(signal) {
  const response = await fetch(`${API_BASE_URL}/api/health`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
    signal,
  })

  if (!response.ok) {
    throw new Error(`Health check failed with HTTP ${response.status}`)
  }

  return response.json()
}

export async function listProjects(signal) {
  const response = await fetch(`${API_BASE_URL}/api/projects`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
    signal,
  })

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Failed to load recent projects'))
  }

  return response.json()
}

export async function getProject(projectId, signal) {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}`,
    {
      method: 'GET',
      headers: { Accept: 'application/json' },
      signal,
    },
  )

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Failed to load project details'))
  }

  return response.json()
}

export async function deleteProject(projectId, signal) {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}`,
    {
      method: 'DELETE',
      headers: { Accept: 'application/json' },
      signal,
    },
  )

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Failed to delete project'))
  }

  return response.json()
}

export async function uploadVideo(file, signal) {
  const formData = new FormData()
  formData.append('file', file)

  const response = await fetch(`${API_BASE_URL}/api/projects/upload`, {
    method: 'POST',
    body: formData,
    signal,
  })

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Audio extraction failed'))
  }

  return response.json()
}

export async function runVad(projectId, signal) {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/vad`,
    {
      method: 'POST',
      headers: { Accept: 'application/json' },
      signal,
    },
  )

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Voice detection failed'))
  }

  return response.json()
}

export async function getVadResults(projectId, signal) {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/vad`,
    {
      method: 'GET',
      headers: { Accept: 'application/json' },
      signal,
    },
  )

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Failed to load VAD results'))
  }

  return response.json()
}

export async function runAnalysis(projectId, options, signal) {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/analyze`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify(options),
      signal,
    },
  )

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Full analysis failed'))
  }

  return response.json()
}

export async function getAnalysisResults(projectId, signal) {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/analysis`,
    {
      method: 'GET',
      headers: { Accept: 'application/json' },
      signal,
    },
  )

  if (!response.ok) {
    throw new Error(
      await parseErrorMessage(response, 'Failed to load analysis results'),
    )
  }

  return response.json()
}

export function getProjectVideoUrl(projectId) {
  return `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/video`
}

export function getProjectAudioUrl(projectId) {
  return `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/audio`
}

export async function getTimeline(projectId, signal) {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/timeline`,
    {
      method: 'GET',
      headers: { Accept: 'application/json' },
      signal,
    },
  )

  if (!response.ok) {
    throw new Error(await parseErrorMessage(response, 'Failed to load timeline'))
  }

  return response.json()
}

export async function saveTimeline(projectId, segments, signal) {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/timeline`,
    {
      method: 'PUT',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
      },
      body: JSON.stringify({ segments }),
      signal,
    },
  )

  if (!response.ok) {
    throw new Error(
      await parseErrorMessage(response, 'Failed to save timeline decisions'),
    )
  }

  return response.json()
}

export async function resetTimeline(projectId, signal) {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/timeline/reset`,
    {
      method: 'POST',
      headers: { Accept: 'application/json' },
      signal,
    },
  )

  if (!response.ok) {
    throw new Error(
      await parseErrorMessage(response, 'Failed to reset timeline decisions'),
    )
  }

  return response.json()
}

export async function exportProjectXml(projectId, signal) {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/export/xml`,
    {
      method: 'POST',
      headers: { Accept: 'application/json' },
      signal,
    },
  )

  if (!response.ok) {
    throw new Error(
      await parseErrorMessage(response, 'Failed to export Premiere Pro XML'),
    )
  }

  return response.json()
}

export async function exportProjectJson(projectId, signal) {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/export/json`,
    {
      method: 'POST',
      headers: { Accept: 'application/json' },
      signal,
    },
  )

  if (!response.ok) {
    throw new Error(
      await parseErrorMessage(response, 'Failed to export analysis JSON backup'),
    )
  }

  return response.json()
}

export function getExportDownloadUrl(downloadPath) {
  if (!downloadPath) {
    return ''
  }
  if (downloadPath.startsWith('http://') || downloadPath.startsWith('https://')) {
    return downloadPath
  }
  return `${API_BASE_URL}${downloadPath.startsWith('/') ? '' : '/'}${downloadPath}`
}

export async function exportProjectMp4(projectId, signal) {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/export/mp4`,
    {
      method: 'POST',
      headers: { Accept: 'application/json' },
      signal,
    },
  )

  if (!response.ok) {
    throw new Error(
      await parseErrorMessage(response, 'Failed to render edited MP4'),
    )
  }

  return response.json()
}

export async function exportProjectWav(projectId, signal) {
  const response = await fetch(
    `${API_BASE_URL}/api/projects/${encodeURIComponent(projectId)}/export/wav`,
    {
      method: 'POST',
      headers: { Accept: 'application/json' },
      signal,
    },
  )

  if (!response.ok) {
    throw new Error(
      await parseErrorMessage(response, 'Failed to render edited WAV'),
    )
  }

  return response.json()
}
