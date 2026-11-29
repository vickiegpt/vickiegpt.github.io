module.exports = {
  content: ['./*.html', './{agent-api,forum,lease,login,portal}/index.html', './assets/*.js'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Inter', 'system-ui', 'sans-serif'],
        serif: ['Inter', 'system-ui', 'sans-serif'],
        mono: ['JetBrains Mono', 'ui-monospace', 'monospace'],
      },
      colors: {
        brand: {50:'#f0f4eb',100:'#e5eddd',200:'#ceddc2',300:'#adc59c',400:'#82a975',500:'#608b56',600:'#3f784f',700:'#1d644c',800:'#184d3d',900:'#193b30'},
        accent: {blue:'#667eea',purple:'#764ba2',pink:'#ff6b9d',teal:'#4ecdc4',gold:'#ffd93d'},
      },
    },
  },
};
