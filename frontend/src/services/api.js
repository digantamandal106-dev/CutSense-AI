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
