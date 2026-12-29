/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: false,
  async headers() {
    return [
      {
        source: '/:path*',
        headers: [
          { key: 'X-Content-Type-Options', value: 'nosniff' },
          { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
          {
            key: 'Content-Security-Policy',
            value:
              "frame-ancestors 'self' http://100.114.148.34:8090 http://127.0.0.1:8090 http://localhost:8090 http://orbitpi:8090 https://*.ts.net",
          },
        ],
      },
    ];
  },
};

export default nextConfig;
