document.addEventListener('DOMContentLoaded',function(){
 var t=document.querySelector('.menu-toggle'),n=document.querySelector('.nav-links');
 if(t&&n){t.addEventListener('click',function(){n.classList.toggle('open');});n.querySelectorAll('a').forEach(function(a){a.addEventListener('click',function(){n.classList.remove('open');});});}
 var els=document.querySelectorAll('.reveal');
 if('IntersectionObserver' in window){var o=new IntersectionObserver(function(es){es.forEach(function(e){if(e.isIntersecting){e.target.classList.add('in');o.unobserve(e.target);}});},{threshold:.12});els.forEach(function(el){o.observe(el);});}else{els.forEach(function(el){el.classList.add('in');});}
});
