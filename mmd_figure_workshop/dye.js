// SPDX-License-Identifier: GPL-3.0-or-later
// A single offline mesh is shared by all viewports. The UI never requests a URL.
(() => {
'use strict';
const by=id=>document.getElementById(id), list=q=>Array.from(document.querySelectorAll(q));
const node=(kind,label)=>{const n=document.createElement(kind);n.textContent=label;return n};
const data=JSON.parse(by('payload').textContent), {codes,names,groups}=data, n=codes.length;
by('payload').remove();
const canvas=by('model3d'), hint=by('hint'), fmt=x=>Number(x).toLocaleString('en-US');
const swatches=[], locks=groups.map(g=>g.lock), selectors=[];
const count=Array(n), area=Array(n), fields=Array(n);
const total=groups.reduce((sum,g)=>sum+g.area.reduce((a,b)=>a+b),0);
let focus=-1, layout=0, render=()=>{}, setSlots=()=>{}, ready=false, failed=false;
const modes=['同步对照','原图',n+' 色','白模'];
by('title').textContent=(n===6?'六色':n+' 色')+'试色台';
document.title=by('title').textContent+' · MMD 手办工坊';
by('stats').textContent=fmt(data.faces)+' 面 · '+groups.length+' 个材质';
by('flat').textContent=modes[2];
function show(slot){
    focus=slot;
    fields.forEach((x,i)=>x.button.setAttribute('aria-pressed',String(i===focus)));
    if(!failed && ready) hint.textContent=slot<0?'拖动旋转，滚轮缩放，按住 Shift 拖动平移。单击部位查色。':
        '已标出「'+names[slot]+'」的 '+fmt(count[slot])+' 个面。再点一次取消。';
    render();
}
function mode(k){
    layout=k;
    list('[data-layout]').forEach(b=>b.setAttribute('aria-pressed',String(+b.dataset.layout===k)));
    by('stage').classList.toggle('split',!k);
    by('labels').replaceChildren();
    for(const index of k?[k]:[1,2]){
        const s=node('span',''); s.append(node('b',modes[index])); by('labels').append(s);
    }
    render();
}
codes.forEach((hex,i)=>{
    const el=node('div',''), input=node('input',''),button=node('button',''),detail=node('small',''),num=node('code','');
    el.className='slot';input.type='color';input.value=data.applied[i];
    input.setAttribute('aria-label','替换 '+names[i]+' '+hex);
    button.append(node('strong',(i+1)+'  '+names[i]),detail);
    button.onclick=()=>show(i===focus?-1:i);
    input.oninput=()=>{num.textContent=input.value.toUpperCase();if(layout===1||layout===3)mode(0);show(-1)};
    num.textContent=input.value.toUpperCase();
    el.append(input,button,num);by('pal').append(el);swatches.push(input);
    fields[i]={detail,num,button};
});
function classify(){
    let changed=0; count.fill(0);area.fill(0);
    groups.forEach((g,j)=>{
        selectors[j].value=String(locks[j]);
        for(let i=0;i<n;i++){
            const slot=locks[j]<0?i:locks[j];
            area[slot]+=g.area[i];count[slot]+=g.count[i];if(slot!==i)changed+=g.count[i];
        }
    });
    fields.forEach((x,i)=>x.detail.textContent=codes[i]+' · '+(100*area[i]/total).toFixed(2)+'% · '+fmt(count[i])+' 面');
    by('changed').textContent='已锁定 '+locks.filter(i=>i>=0).length+' 个材质，和原分类相差 '+fmt(changed)+' 面。衣料底色优先使用指定底色和已有锁定，未指定时取面积最大的颜色。';
    by('sample').setAttribute('aria-pressed',String(groups.every((g,i)=>locks[i]===g.lock)));
    by('plain').setAttribute('aria-pressed',String(groups.every((g,i)=>locks[i]===g.dominant)));
    setSlots();show(-1);
}
groups.forEach((g,j)=>{
    const wrap=node('label',''),text=node('span',g.id+' · '+g.label),sel=node('select','');
    text.title=text.textContent;
    sel.add(new Option('保留原分类','-1'));
    names.forEach((name,i)=>sel.add(new Option((i+1)+' · '+name,String(i))));
    sel.onchange=()=>{locks[j]=Number(sel.value);classify()};
    selectors.push(sel);wrap.append(text,sel);by('rules').append(wrap);
});
by('sample').onclick=()=>{groups.forEach((g,i)=>locks[i]=g.lock);classify()};
by('plain').onclick=()=>{groups.forEach((g,i)=>locks[i]=g.dominant);classify()};
by('reset').onclick=()=>{swatches.forEach((x,i)=>{x.value=codes[i];fields[i].num.textContent=codes[i]});show(-1)};
by('download').onclick=()=>{
    const rows=[['编号','颜色名','原始 HEX','面积占比','三角面','替换 HEX','自有耗材名','锁定材质编号','底色材质编号']];
    codes.forEach((hex,i)=>{
        const val=swatches[i].value.toUpperCase(), ids=groups.filter((g,j)=>locks[j]===i).map(g=>g.id).join(',');
        const label=String(names[i]).replace(/^[\s\uFEFF]*[=+\-@]/,"'$&").replace(/[\r\n]/g,' ');
        rows.push([i+1,label,hex,(100*area[i]/total).toFixed(3)+'%',count[i],val===hex?'':val,'',ids,groups.filter(g=>g.dominant===i).map(g=>g.id).join(',')]);
    });
    const csv=rows.map(row=>row.map(x=>'"'+String(x).replace(/"/g,'""')+'"').join(',')).join('\r\n')+'\r\n';
    const a=node('a',''),u=URL.createObjectURL(new Blob(['\ufeff',csv],{type:'text/csv;charset=utf-8'}));
    a.href=u;a.download='试色台_'+n+'色.csv';a.click();setTimeout(()=>URL.revokeObjectURL(u),5000);
};
list('[data-layout]').forEach(b=>b.onclick=()=>mode(+b.dataset.layout));
classify();mode(0);

const vertex=[
'#version 300 es',
'layout(location=0) in vec3 point; layout(location=1) in vec3 normal;',
'layout(location=2) in float id; layout(location=3) in vec2 uv;',
'layout(location=4) in float layer; uniform mat3 rotation;',
'uniform vec2 scale,pan; uniform vec3 center;',
'out vec3 N; out vec3 tex; flat out int slot;',
'void main(){vec3 q=rotation*(point-center);gl_Position=vec4(q.xy*scale+pan,q.z*.48,1.);',
'N=rotation*normal; tex=vec3(uv,layer);slot=int(id);}'
].join('\n');
const fragment=[
'#version 300 es','precision highp float; precision highp sampler2DArray;',
'in vec3 N; in vec3 tex; flat in int slot;',
'uniform int mode, focus; uniform vec3 palette[32]; uniform sampler2DArray maps; out vec4 pixel;',
'void main(){if(mode==3){pixel=vec4(float(slot+1)/255.,0.,0.,1.);return;}',
'vec3 norm=normalize(N); if(norm.z>0.)norm=-norm;',
'vec3 col=mode==0?texture(maps,tex).rgb:(mode==1?palette[slot]:vec3(.92,.90,.873));',
'float diffuse=dot(norm,normalize(vec3(-.46,.74,-.65)));',
'float rim=pow(max(1.+norm.z,0.),2.)*.24;',
'float spec=pow(max(dot(norm,normalize(vec3(-.25,.44,-.83))),0.),23.)*.041;',
'vec3 rgb=col*(.773+.235*diffuse+.032*(-norm.z))+vec3(.52,.76,1.)*rim+spec;',
'if(focus>=0&&slot!=focus)rgb=mix(vec3(.09,.135,.165),vec3(dot(rgb,vec3(.24,.65,.11))),.29);',
'pixel=vec4(rgb,1.);}'
].join('\n');
function fail(e){
    failed=true;hint.className='error';hint.textContent='预览载入失败，请使用支持 WebGL 2 的浏览器。色卡仍可导出。'+e.message;
    by('stage').dataset.ready='error';
}
async function start(){
    const gl=canvas.getContext('webgl2',{alpha:true,antialias:true,premultipliedAlpha:false});
    if(!gl)throw Error('WebGL 2');
    const p=gl.createProgram();
    for(const [kind,src] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]){
        const s=gl.createShader(kind);gl.shaderSource(s,src);gl.compileShader(s);
        if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));
        gl.attachShader(p,s);
    }
    gl.linkProgram(p);
    if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(p));
    gl.useProgram(p);
    const un=k=>gl.getUniformLocation(p,k);
    function bytes(str){
        const b=atob(str),x=new Uint8Array(b.length);
        for(let i=0;i<x.length;i++)x[i]=b.charCodeAt(i);
        return x;
    }
    const points=bytes(data.points), ids=bytes(data.indices), view=new DataView(points.buffer);
    delete data.points;delete data.indices;
    gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer());gl.bufferData(gl.ARRAY_BUFFER,points,gl.STATIC_DRAW);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,gl.createBuffer());gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,ids,gl.STATIC_DRAW);
    function attr(i,n,t,norm,off,stride=28){
        gl.enableVertexAttribArray(i);gl.vertexAttribPointer(i,n,t,norm,stride,off);
    }
    attr(0,3,gl.FLOAT,false,0);attr(1,3,gl.BYTE,true,12);attr(3,2,gl.FLOAT,false,16);attr(4,1,gl.UNSIGNED_SHORT,false,24);
    const slots=new Uint8Array(points.length/28), buf=gl.createBuffer();
    setSlots=()=>{
        for(let j=0;j<slots.length;j++){
            const i=j*28, option=locks[view.getUint16(i+26,true)];
            slots[j]=option<0?points[i+15]:option;
        }
        gl.bindBuffer(gl.ARRAY_BUFFER,buf);gl.bufferData(gl.ARRAY_BUFFER,slots,gl.DYNAMIC_DRAW);
    };
    setSlots();attr(2,1,gl.UNSIGNED_BYTE,false,0,1);
    gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL);gl.disable(gl.DITHER);
    const t=gl.TEXTURE_2D_ARRAY;gl.bindTexture(t,gl.createTexture());
    gl.pixelStorei(gl.UNPACK_ALIGNMENT,1);
    for(let i=0;i<data.textures.length;i++){
        const x=new Image();x.src=data.textures[i];await x.decode();
        const side=x.width;
        if(!i)gl.texStorage3D(t,1+Math.log2(side),gl.RGBA8,side,side,data.textures.length);
        // WebGL disallows UNPACK_FLIP_Y_WEBGL on typed arrays in 3D texture uploads.
        const scratch=document.createElement('canvas');scratch.width=side;scratch.height=side;
        const ctx=scratch.getContext('2d');ctx.translate(0,side);ctx.scale(1,-1);ctx.drawImage(x,0,0);
        const img=ctx.getImageData(0,0,side,side);
        gl.texSubImage3D(t,0,0,0,i,side,side,1,gl.RGBA,gl.UNSIGNED_BYTE,new Uint8Array(img.data.buffer));
        data.textures[i]=null;
    }
    gl.generateMipmap(t);gl.uniform1i(un('maps'),0);
    const format=data.index===2?gl.UNSIGNED_SHORT:gl.UNSIGNED_INT;
    let yaw=0,pitch=0,zoom=1,dx=0,dy=0,z=0,pending=false,drag=null;
    const limit=(v,a,b)=>Math.min(b,Math.max(a,v));
    const [ex,ey,ez]=data.extent;
    const frame=()=>Math.max(ez,.14,Math.min(1,Math.max(ex,ey))*.30);
    function draw(pick=false){
        const w=canvas.width,h=canvas.height,half=layout===0,w0=half?w>>1:w;
        if(!w0||!h)return;
        const rgb=swatches.flatMap(s=>[1,3,5].map(i=>parseInt(s.value.slice(i,i+2),16)/255));
        gl.clearColor(0,0,0,0);gl.clear(gl.DEPTH_BUFFER_BIT|gl.COLOR_BUFFER_BIT);
        gl.uniform3fv(un('palette[0]'),rgb);gl.uniform1i(un('focus'),focus);
        const a=Math.cos(yaw),b=Math.sin(yaw),u=Math.cos(pitch),v=Math.sin(pitch);
        gl.uniformMatrix3fv(un('rotation'),false,[a,-b*v,b*u,-b,-a*v,a*u,0,u,v]);
        gl.uniform3f(un('center'),0,0,z);
        const span=1.14*Math.max(frame(),Math.max(ex,ey)*h/w0)/zoom;
        gl.uniform2f(un('scale'),2*h/(span*w0),2/span);gl.uniform2f(un('pan'),dx,dy);
        for(let i=0;i<(half?2:1);i++){
            gl.viewport(i*w0,0,w0,h);gl.uniform1i(un('mode'),pick?3:(half?i:layout-1));
            gl.drawElements(gl.TRIANGLES,data.faces*3,format,0);
        }
    }
    render=()=>{if(!pending){pending=true;requestAnimationFrame(()=>{pending=false;draw()})}};
    function resize(){
        const scale=limit(window.devicePixelRatio||1,1.2,2);
        canvas.width=2*Math.max(1,Math.round(canvas.clientWidth*scale*.5));canvas.height=Math.max(1,Math.round(canvas.clientHeight*scale));render();
    }
    function camera(k){
        yaw=k==='side'?Math.PI/2:k==='back'?Math.PI:0;pitch=0;dx=dy=0;
        z=ez*(k==='upper'?.30:k==='lower'?-.30:0);zoom=['upper','middle','lower'].includes(k)?2.2:1;
        list('[data-look]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.look===k)));render();
    }
    const magnify=f=>{zoom=limit(zoom*f,.2,16);render()};
    list('[data-look]').forEach(b=>b.onclick=()=>camera(b.dataset.look));
    by('fit').onclick=()=>camera('front');by('plus').onclick=()=>magnify(1.2);by('minus').onclick=()=>magnify(1/1.2);
    function inspect(e){
        const r=canvas.getBoundingClientRect(),pixel=new Uint8Array(4);
        draw(true);
        gl.readPixels(Math.floor((e.clientX-r.left)*canvas.width/r.width),canvas.height-1-Math.floor((e.clientY-r.top)*canvas.height/r.height),1,1,gl.RGBA,gl.UNSIGNED_BYTE,pixel);
        const k=pixel[0]-1;show(k===focus||k<0||k>=n?-1:k);draw();
    }
    canvas.onwheel=e=>{e.preventDefault();magnify(Math.exp(-e.deltaY*.0014))};
    canvas.onpointerdown=e=>{if(!e.isPrimary)return;canvas.setPointerCapture(e.pointerId);drag={x:e.clientX,y:e.clientY,a:yaw,b:pitch,dx,dy,pan:e.button===2||e.shiftKey,travel:0}};
    canvas.oncontextmenu=e=>e.preventDefault();
    canvas.onpointermove=e=>{
        if(!drag||!e.isPrimary)return;
        const x=e.clientX-drag.x,y=e.clientY-drag.y;drag.travel=Math.max(drag.travel,Math.hypot(x,y));
        if(drag.travel<4)return;
        if(drag.pan){dx=drag.dx+2*x/canvas.clientWidth*(layout===0?2:1);dy=drag.dy-2*y/canvas.clientHeight}
        else{yaw=drag.a+x*.012;pitch=limit(drag.b-y*.012,-1.57,1.57)}
        render();
    };
    canvas.onpointerup=e=>{if(!e.isPrimary)return;if(drag&&drag.travel<4&&!drag.pan)inspect(e);drag=null};
    canvas.onlostpointercapture=()=>{drag=null};
    canvas.onkeydown=e=>{
        const k=e.key;
        if(!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','Escape','+','-'].includes(k))return;
        e.preventDefault();if(k==='Home')camera('front');if(k==='Escape')show(-1);
        if(k==='+'||k==='-')magnify(k==='+'?1.13:.885);
        yaw+=k==='ArrowLeft'?-.15:k==='ArrowRight'?.15:0;
        pitch=limit(pitch+(k==='ArrowUp'?.09:k==='ArrowDown'?-.09:0),-1.57,1.57);render();
    };
    new ResizeObserver(resize).observe(canvas);
    canvas.addEventListener('webglcontextlost',()=>fail(Error('WebGL 上下文已丢失，请刷新页面。')));
    resize();camera('front');draw();
    const err=gl.getError();if(err!==gl.NO_ERROR)throw Error('WebGL '+err);
    ready=true;show(-1);by('stage').dataset.ready='ok';
}
start().catch(fail);
})();
