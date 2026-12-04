import { defineConfig } from 'vite'

export default defineConfig({
    base: './',
    server: {
        proxy: {
            '/admin': 'http://localhost:8000',
            '/media': 'http://localhost:8000'
        }
    }
})
