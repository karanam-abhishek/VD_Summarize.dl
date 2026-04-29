import { useState, useRef } from 'react'
import { useNavigate } from 'react-router-dom'

export default function Dashboard() {
  const navigate = useNavigate();
  const userStr = localStorage.getItem('user');
  const user = userStr ? JSON.parse(userStr) : null;
  const username = user?.username || 'User';

  const handleLogout = () => {
    localStorage.removeItem('user');
    navigate('/auth');
  };

  const [file, setFile] = useState(null)
  const [youtubeUrl, setYoutubeUrl] = useState('')
  const [videoName, setVideoName] = useState('')
  const historyKey = `summary_history_${user?.id || 'default'}`;
  const [history, setHistory] = useState(() => JSON.parse(localStorage.getItem(historyKey) || '[]'))
  const [selectedHistoryItem, setSelectedHistoryItem] = useState(null)
  const [dragActive, setDragActive] = useState(false)
  const [mode, setMode] = useState('prompt') // prompt, category, timestamp
  const [prompt, setPrompt] = useState('')
  const [category, setCategory] = useState('')
  const [startTime, setStartTime] = useState('')
  const [endTime, setEndTime] = useState('')

  const [isProcessing, setIsProcessing] = useState(false)
  const [resultVideoUrl, setResultVideoUrl] = useState(null)
  const [progress, setProgress] = useState(0)
  const [elapsedTime, setElapsedTime] = useState(0)
  const [processingMessage, setProcessingMessage] = useState('Uploading...')

  const formatTime = (seconds) => {
    const m = Math.floor(seconds / 60).toString().padStart(2, '0');
    const s = (seconds % 60).toString().padStart(2, '0');
    return `${m}:${s}`;
  }

  // Drag and drop handlers
  const handleDrag = (e) => {
    e.preventDefault()
    e.stopPropagation()
    if (e.type === 'dragenter' || e.type === 'dragover') {
      setDragActive(true)
    } else if (e.type === 'dragleave') {
      setDragActive(false)
    }
  }

  const handleDrop = (e) => {
    e.preventDefault()
    e.stopPropagation()
    setDragActive(false)
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      handleFileSelected(e.dataTransfer.files[0])
    }
  }

  const handleChange = (e) => {
    e.preventDefault()
    if (e.target.files && e.target.files[0]) {
      handleFileSelected(e.target.files[0])
    }
  }

  const handleFileSelected = (selectedFile) => {
    if (selectedFile.type.startsWith('video/')) {
      setFile(selectedFile)
      setSelectedHistoryItem(null)
      setYoutubeUrl('')
      setVideoName('')
      setResultVideoUrl(null)
    } else {
      alert("Please select a valid video file.")
    }
  }

  const handleHistoryClick = (item) => {
    setSelectedHistoryItem(item)
    setFile(null)
    setYoutubeUrl('')
    setResultVideoUrl(item.resultUrl)
  }

  const handleDeleteHistoryItem = (e, id) => {
    e.stopPropagation();
    setHistory(prev => {
      const updated = prev.filter(item => item.id !== id);
      localStorage.setItem(historyKey, JSON.stringify(updated));
      return updated;
    });
    // If the deleted item was currently selected, clear the selection
    if (selectedHistoryItem?.id === id) {
      setSelectedHistoryItem(null);
      setResultVideoUrl(null);
    }
  }

  const handleGenerate = async (e) => {
    e.preventDefault()
    if (!file && !youtubeUrl && !selectedHistoryItem) return

    setIsProcessing(true)
    setProgress(0)
    setElapsedTime(0)
    setProcessingMessage(selectedHistoryItem ? 'Reusing background video...' : (youtubeUrl ? 'Queueing video...' : 'Uploading video...'))

    try {
      const formData = new FormData()
      if (file) {
        formData.append('video', file)
      } else if (selectedHistoryItem && selectedHistoryItem.serverFilePath) {
        formData.append('existing_video', selectedHistoryItem.serverFilePath)
      } else if (youtubeUrl) {
        formData.append('youtube_url', youtubeUrl)
      }
      formData.append('mode', mode)
      if (prompt) formData.append('prompt', prompt)
      if (category) formData.append('category', category)
      if (startTime) formData.append('start_time', startTime)
      if (endTime) formData.append('end_time', endTime)

      const response = await fetch('http://localhost:8000/api/summarize', {
        method: 'POST',
        body: formData,
      })

      if (!response.ok) {
        throw new Error('Backend responded with an error')
      }

      const data = await response.json()
      console.log("Job queued:", data)
      const jobId = data.job_id
      const serverFilePath = data.file_location;
      const originalFilename = data.original_filename;

      setProcessingMessage('Video queued! Starting to process...')

      let currentElapsed = 0;
      const pollInterval = setInterval(async () => {
        currentElapsed++;
        setElapsedTime(currentElapsed);

        try {
          const statusRes = await fetch(`http://localhost:8000/api/status/${jobId}`);
          if (statusRes.ok) {
            const statusData = await statusRes.json();
            setProgress(statusData.progress || 0);
            setProcessingMessage(statusData.message || 'Processing...');

            if (statusData.status === 'completed') {
              clearInterval(pollInterval);
              setIsProcessing(false);
              if (statusData.video_url) {
                setResultVideoUrl(statusData.video_url);

                setHistory(prev => {
                  let baseName = videoName || originalFilename || 'Video';
                  let finalName = baseName;
                  let counter = 1;
                  
                  // Increment name if it already exists
                  while (prev.some(item => item.name === finalName)) {
                    finalName = `${baseName} ${counter}`;
                    counter++;
                  }
                  
                  const newItem = {
                    id: jobId,
                    name: finalName,
                    serverFilePath: serverFilePath || '',
                    resultUrl: statusData.video_url,
                    date: new Date().toLocaleString()
                  };

                  const updated = [newItem, ...prev];
                  localStorage.setItem(historyKey, JSON.stringify(updated));
                  return updated;
                });
              }
            } else if (statusData.status === 'error') {
              clearInterval(pollInterval);
              setIsProcessing(false);
              alert("Error during processing: " + statusData.message);
            }
          }
        } catch (err) {
          console.error("Polling error", err);
        }
      }, 1000);

    } catch (error) {
      console.error("Error during generation:", error)
      alert("Failed to queue the video. Check if the backend is running.")
      setIsProcessing(false)
    }
  }

  return (
    <div style={{ display: 'flex', minHeight: '100vh', width: '100vw' }}>
      {/* Sidebar History */}
      <aside style={{ width: '280px', borderRight: '1px solid var(--border-glass)', background: 'rgba(255,255,255,0.02)', padding: '1.5rem', overflowY: 'auto' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.5rem' }}>
          <h3 style={{ fontSize: '1.2rem', color: 'var(--text-main)', margin: 0 }}>History</h3>
          <button 
            className="btn btn-primary" 
            style={{ padding: '0.4rem 0.8rem', fontSize: '0.8rem' }}
            onClick={() => {
              setSelectedHistoryItem(null);
              setFile(null);
              setYoutubeUrl('');
              setResultVideoUrl(null);
            }}
          >
            + New
          </button>
        </div>
        {history.length === 0 ? (
          <p style={{ fontSize: '0.9rem' }}>No past videos yet.</p>
        ) : (
          <div className="flex-col gap-4">
            {history.map(item => (
              <div
                key={item.id}
                className="glass-panel"
                style={{ padding: '1rem', cursor: 'pointer', border: selectedHistoryItem?.id === item.id ? '1px solid var(--primary-color)' : '', position: 'relative' }}
                onClick={() => handleHistoryClick(item)}
              >
                <div style={{ paddingRight: '1.5rem', fontWeight: 'bold', fontSize: '0.9rem', marginBottom: '0.3rem', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={item.name}>
                  {item.name}
                </div>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>{item.date}</div>
                <button
                  onClick={(e) => handleDeleteHistoryItem(e, item.id)}
                  style={{ position: 'absolute', top: '0.8rem', right: '0.8rem', background: 'transparent', border: 'none', color: 'var(--text-muted)', cursor: 'pointer', fontSize: '1rem', padding: '0.2rem' }}
                  title="Delete Video"
                >
                  ✕
                </button>
              </div>
            ))}
          </div>
        )}
      </aside>

      {/* Main Content */}
      <div className="container" style={{ flex: 1, position: 'relative' }}>
        <div style={{ position: 'absolute', top: '2rem', right: '2rem', display: 'flex', alignItems: 'center', gap: '1rem', zIndex: 10 }}>
          <span style={{ color: 'var(--text-muted)' }}>Hello, {username}</span>
          <button className="btn btn-secondary" onClick={handleLogout} style={{ padding: '0.4rem 0.8rem', fontSize: '0.8rem' }}>Log Out</button>
        </div>
        <header className="flex-center flex-col mb-8 animate-fade-in" style={{ marginTop: '2rem' }}>
          <h1>VD Summarize.dl</h1>
          <p>Transforms educational videos into concise clips that highlight key concepts and meaningful insights.</p>
        </header>

        <main className="flex-col gap-6 animate-fade-in" style={{ animationDelay: '0.2s', alignSelf: 'center', maxWidth: '800px', margin: '0 auto' }}>

          {/* Input Section */}
          <section className="glass-panel w-full">
            <h2>1. Video Source</h2>

            {selectedHistoryItem ? (
              <div style={{ marginTop: '1rem', padding: '1.5rem', background: 'rgba(255,255,255,0.05)', borderRadius: '8px', border: '1px solid var(--primary-color)' }}>
                <p>Reusing original video: <strong style={{ color: 'white', wordBreak: 'break-all' }}>{selectedHistoryItem.name}</strong></p>
                <button
                  className="btn btn-secondary mt-4"
                  onClick={() => setSelectedHistoryItem(null)}
                  style={{ fontSize: '0.8rem', padding: '0.5rem 1rem' }}
                >Clear Selection</button>
              </div>
            ) : (
              <>
                <div style={{ marginTop: '1rem', marginBottom: '1rem' }}>
                  <label style={{ display: 'block', marginBottom: '0.5rem', fontWeight: 'bold' }}>Paste a YouTube URL:</label>
                  <input
                    type="text"
                    placeholder="https://www.youtube.com/watch?v=..."
                    value={youtubeUrl}
                    onChange={(e) => {
                      setYoutubeUrl(e.target.value);
                      if (e.target.value) setFile(null); // Clear file if URL is entered
                    }}
                    style={{ padding: '0.8rem', width: '100%', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.1)', background: 'rgba(0,0,0,0.2)', color: 'white' }}
                  />
                </div>

                <div style={{ textAlign: 'center', opacity: 0.6, marginBottom: '1rem' }}>— OR —</div>

                <div
                  className={`dropzone ${dragActive ? 'active' : ''}`}
                  onDragEnter={handleDrag}
                  onDragLeave={handleDrag}
                  onDragOver={handleDrag}
                  onDrop={handleDrop}
                >
                  <input
                    type="file"
                    accept="video/*"
                    className="hidden"
                    id="file-upload"
                    onChange={(e) => {
                      setYoutubeUrl(''); // Clear URL if file is selected
                      handleChange(e);
                    }}
                    style={{ display: 'none' }}
                  />
                  <label htmlFor="file-upload" style={{ cursor: 'pointer', display: 'block' }}>
                    <div className="dropzone-icon">📥</div>
                    {file ? (
                      <p style={{ color: 'var(--text-main)', fontWeight: 'bold', wordBreak: 'break-all', overflowWrap: 'break-word', whiteSpace: 'normal' }}>
                        {file.name} ({(file.size / (1024 * 1024)).toFixed(2)} MB)
                      </p>
                    ) : (
                      <p>Upload a local video (Drag and drop or click to browse)</p>
                    )}
                  </label>
                </div>
              </>
            )}

            {(file || youtubeUrl) && !selectedHistoryItem && (
              <div style={{ marginTop: '1.5rem', paddingTop: '1.5rem', borderTop: '1px solid var(--border-glass)' }}>
                <label style={{ display: 'block', marginBottom: '0.5rem', fontWeight: 'bold' }}>Name this video (Optional):</label>
                <input
                  type="text"
                  placeholder="e.g. Vacation 2023, Podcast Ep 5"
                  value={videoName}
                  onChange={(e) => setVideoName(e.target.value)}
                  style={{ padding: '0.8rem', width: '100%', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.1)', background: 'rgba(0,0,0,0.2)', color: 'white' }}
                />
              </div>
            )}
          </section>

          {/* Configuration Section */}
          {(file || youtubeUrl || selectedHistoryItem) && (
            <section className="glass-panel w-full animate-fade-in">
              <h2>2. Configure Summary</h2>
              <div className="tabs mt-4">
                <div
                  className={`tab ${mode === 'prompt' ? 'active' : ''}`}
                  onClick={() => setMode('prompt')}
                >
                  AI Prompt
                </div>
                <div
                  className={`tab ${mode === 'category' ? 'active' : ''}`}
                  onClick={() => setMode('category')}
                >
                  Category Search
                </div>
                <div
                  className={`tab ${mode === 'timestamp' ? 'active' : ''}`}
                  onClick={() => setMode('timestamp')}
                >
                  Manual Timestamps
                </div>
              </div>

              <form onSubmit={handleGenerate} className="flex-col gap-4">
                {mode === 'prompt' && (
                  <div>
                    <textarea
                      rows="3"
                      placeholder="E.g., Give me a 30-second summary highlighting all the funny moments..."
                      value={prompt}
                      onChange={(e) => setPrompt(e.target.value)}
                      required
                    ></textarea>
                  </div>
                )}

                {mode === 'category' && (
                  <div>
                    <select
                      value={category}
                      onChange={(e) => setCategory(e.target.value)}
                      required
                    >
                      <option value="" disabled>Select a category...</option>
                      <option value="action">Action Sequences</option>
                      <option value="dialogue">Important Dialogue</option>
                      <option value="people">Segments with People</option>
                      <option value="scenery">Scenery and Landscapes</option>
                    </select>
                  </div>
                )}

                {mode === 'timestamp' && (
                  <div style={{ display: 'flex', gap: '1rem' }}>
                    <div style={{ flex: 1 }}>
                      <label style={{ display: 'block', marginBottom: '0.5rem', fontSize: '0.9rem', color: 'var(--text-muted)' }}>Start Time (e.g. 01:20)</label>
                      <input
                        type="text"
                        placeholder="00:00"
                        value={startTime}
                        onChange={(e) => setStartTime(e.target.value)}
                        required
                      />
                    </div>
                    <div style={{ flex: 1 }}>
                      <label style={{ display: 'block', marginBottom: '0.5rem', fontSize: '0.9rem', color: 'var(--text-muted)' }}>End Time (e.g. 02:40)</label>
                      <input
                        type="text"
                        placeholder="00:00"
                        value={endTime}
                        onChange={(e) => setEndTime(e.target.value)}
                        required
                      />
                    </div>
                  </div>
                )}

                <button
                  type="submit"
                  className="btn btn-primary mt-4"
                  disabled={isProcessing}
                  style={{ width: '100%', fontSize: '1.1rem', padding: '1rem', minHeight: '60px' }}
                >
                  {isProcessing ? (
                    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '0.4rem' }}>
                      <span style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', fontWeight: 'bold' }}>
                        <span className="spinner"></span> Processing Video ({progress}%)
                      </span>
                    </div>
                  ) : 'Generate Short Video'}
                </button>
              </form>
            </section>
          )}

          {/* Result Section */}
          {resultVideoUrl && (
            <section className="glass-panel w-full animate-fade-in" style={{ boxShadow: '0 0 80px rgba(84, 172, 191, 0.2)' }}>
              <h2>3. Your Summary</h2>
              <div className="mt-4" style={{ borderRadius: '12px', overflow: 'hidden', background: '#000' }}>
                <video
                  src={resultVideoUrl}
                  controls
                  style={{ width: '100%', display: 'block', maxHeight: '500px' }}
                  autoPlay
                />
              </div>
              <div className="flex-center mt-4 gap-4">
                <a href={resultVideoUrl} download="summary.mp4" className="btn btn-primary" style={{ textDecoration: 'none' }}>
                  ⬇️ Download MP4
                </a>
                <button className="btn btn-secondary" onClick={() => setResultVideoUrl(null)}>
                  Generate Another
                </button>
              </div>
            </section>
          )}

        </main>
      </div>
    </div>
  )
}


