"use strict";
const $ = (id) => document.getElementById(id);
const state = {
  filename: "", extracted: null, titleJa: "", translatedChunks: [],
  translating: false, finished: false, controller: null, generation: 0,
  speaking: false, paused: false, speechSegments: [], speechIndex: 0, speechGeneration: 0,
  voices: [], config: null, browserAvailability: "unknown"
};

function processState(text, mode="") {
  $("processLabel").textContent = text;
  $("processPill").className = `process-pill ${mode}`;
}
function inform(text, type="error") {
  const el = $("message");
  el.textContent = text;
  el.className = `message ${type === "info" ? "info" : ""}`;
}
function clearInfo(){ $("message").className = "message hidden"; $("message").textContent = ""; }
function fmt(n){ return new Intl.NumberFormat("ja-JP").format(n); }
function setProgress(label, current, total){
  $("progressWrap").classList.remove("hidden");
  const percent = total ? Math.round(current / total * 100) : 0;
  $("progressText").textContent = label;
  $("progressRatio").textContent = `${percent}%`;
  $("progressBar").style.width = `${percent}%`;
}
function disableProgress(){ $("progressWrap").classList.add("hidden"); }
function updateButtons(){
  const ready = !!state.extracted;
  $("retranslateBtn").disabled = !ready || state.translating;
  $("jsonBtn").disabled = !ready;
  $("txtBtn").disabled = !ready;
  $("playBtn").disabled = !getSpeechText().trim() || !("speechSynthesis" in window);
  $("pauseBtn").disabled = !state.speaking;
  $("stopBtn").disabled = !state.speaking;
}
function getSpeechText(){
  if($("speechSource").value === "original") {
    return state.extracted ? `${state.extracted.title}\n\n${state.extracted.body}` : "";
  }
  return [state.titleJa, ...state.translatedChunks.filter(Boolean)].join("\n\n");
}
function getTranslationText(){return state.translatedChunks.filter(Boolean).join("\n\n");}
function resetPaper(filename){
  if(state.controller) state.controller.abort();
  stopSpeech(); state.generation++;
  state.filename = filename; state.extracted = null; state.titleJa = "";
  state.translatedChunks = []; state.translating = false; state.finished = false;
  $("sourceTitle").textContent = "PDFを解析しています…";
  $("targetTitle").textContent = "本文抽出後、翻訳できます。";
  $("charCount").textContent = "";
  $("originalStats").textContent = "--"; $("translationStats").textContent = "--";
  emptyPane("originalBody", "PDFを解析しています…");
  emptyPane("translatedBody", "本文を抽出後に翻訳します");
  disableProgress(); clearInfo(); updateButtons();
}
function emptyPane(id, label){
  const el = $(id); el.replaceChildren(); el.classList.add("empty");
  const span = document.createElement("span"); span.style.color = "#8ea1b5";span.style.fontSize = "12px";span.textContent = label;
  el.append(span);
}
function renderOriginal(){
  const container = $("originalBody"); container.replaceChildren(); container.classList.remove("empty");
  for(const block of state.extracted.blocks){
    const el = document.createElement(block.kind === "heading" ? "h4" : "p");
    el.textContent = block.text; container.append(el);
  }
  $("originalStats").textContent = `${fmt(state.extracted.characters)} 文字`;
}
function renderTranslation(){
  const container = $("translatedBody"); container.replaceChildren();
  const chunks = state.translatedChunks.filter(Boolean);
  if(!chunks.length){emptyPane("translatedBody", "翻訳を生成しています…");return;}
  container.classList.remove("empty");
  for (const chunk of chunks){
    const p = document.createElement("p"); p.textContent = chunk;
    container.append(p);
  }
  const txt = getTranslationText();
  $("translationStats").textContent = `${fmt(txt.length)} 文字`;
}
function bytes(n){return n > 1048576 ? `${(n/1048576).toFixed(1)} MB` : `${Math.ceil(n/1024)} KB`;}
async function upload(file){
  if(!file) return;
  if(!file.name.toLowerCase().endsWith(".pdf")){inform("PDFファイルを選択してください。");return;}
  if(file.size > 30*1024*1024){inform("PDFは30 MB以下にしてください。");return;}
  resetPaper(file.name);
  const token = state.generation;
  $("fileInfo").classList.remove("hidden");$("fileName").textContent=file.name;$("fileSize").textContent=bytes(file.size);
  processState("タイトル・本文を抽出中", "working");
  setProgress("PDFの文字列・見出しを解析しています",0,1);
  const fd = new FormData(); fd.append("pdf", file, file.name);
  try{
    const response = await fetch("api/extract", {method:"POST",body:fd});
    const data = await response.json();
    if(!response.ok) throw new Error(data.detail || `解析エラー（HTTP ${response.status}）`);
    if(token !== state.generation)return;
    state.extracted=data;
    $("sourceTitle").textContent=data.title || "（タイトルを検出できませんでした）";
    $("charCount").textContent=`本文 ${fmt(data.characters)} 文字・段落 ${fmt(data.paragraph_count)}`;
    renderOriginal();updateButtons();
    if(!data.body.trim()){
      processState("本文が見つかりません", "error"); disableProgress();
      inform("PDFから本文を取得できませんでした。画像スキャンPDFにはOCRが必要です。");return;
    }
    disableProgress();
    const canUseBrowser = $("translationMode").value === "browser"
      && state.browserAvailability === "available" && window.isSecureContext;
    const canUseApi = $("translationMode").value === "libretranslate" && state.config?.libretranslate_configured;
    if(canUseBrowser || canUseApi){
      await translatePaper();
    } else {
      processState("PDFの抽出が完了しました", "done");
      $("targetTitle").textContent = "翻訳を開始すると日本語タイトルを表示します。";
      emptyPane("translatedBody", "「日本語に翻訳する」を押してください。");
      inform("原文は読み上げ可能です。翻訳の開始には左側の「日本語に翻訳する」を押してください。", "info");
    }
  }catch(error){
    if(token !== state.generation)return;
    processState("PDF処理に失敗", "error");disableProgress();
    inform(error.message || String(error));updateButtons();
  }
}
function splitForBrowserTranslation(text, maxChars=850){
  const blocks = text.split(/\n\s*\n/u).map(x=>x.trim()).filter(Boolean);
  const out=[];
  for(let block of blocks){
    while(block.length > maxChars){
      const prefix=block.slice(0,maxChars);
      const candidates=[prefix.lastIndexOf(". "),prefix.lastIndexOf("。"),prefix.lastIndexOf(", "),prefix.lastIndexOf(" ")];
      const pos=Math.max(...candidates);
      const cut=pos >= Math.round(maxChars*.55) ? pos+1 : maxChars;
      out.push(block.slice(0,cut).trim());
      block=block.slice(cut).trim();
    }
    if(block)out.push(block);
  }
  return out;
}
function applyTranslatedChunk(index, text, count, total){
  state.translatedChunks[index]=text;
  renderTranslation();
  setProgress(`本文を翻訳しています（${count} / ${total}）`,count,total);
  updateButtons();
}
async function translatePaper(){
  if(!state.extracted || state.translating)return;
  const mode=$("translationMode").value;
  if(mode === "libretranslate" && !state.config?.libretranslate_configured){
    inform("LibreTranslateのAPI接続先が未設定です。.env.pi3のLIBRETRANSLATE_URLを設定してください。");return;
  }
  if(mode === "browser" && (!window.isSecureContext || !("Translator" in self))){
    inform("ブラウザ内蔵翻訳を使えません。Chrome/Edgeのデスクトップ版をHTTPSまたはlocalhost（SSHトンネル）で開いてください。LibreTranslateも代替として利用できます。");return;
  }
  stopSpeech();
  if(state.controller)state.controller.abort();
  const controller=new AbortController();state.controller=controller;
  const token=state.generation;
  state.translating=true;state.finished=false;state.translatedChunks=[];state.titleJa="";
  $("targetTitle").textContent="タイトルを翻訳中です…";
  emptyPane("translatedBody","翻訳しています…");
  $("translationStats").textContent="--";
  processState("日本語に翻訳中","working");clearInfo();setProgress("翻訳を開始しています",0,1);updateButtons();
  try{
    if(mode === "browser"){
      // create() runs in the click handler when a language pack needs downloading.
      const translatorPromise=Translator.create({
        sourceLanguage:"en",targetLanguage:"ja",
        monitor(m){m.addEventListener("downloadprogress",(e)=>{
          if(token===state.generation)setProgress("翻訳用言語パックをダウンロード中",e.loaded||0,e.total||1);
        });}
      });
      const translator=await translatorPromise;
      try{
        if(state.extracted.title){
          state.titleJa=await translator.translate(state.extracted.title,{signal:controller.signal});
          if(token!==state.generation || controller.signal.aborted)return;
          $("targetTitle").textContent=state.titleJa;
        }
        const chunks=splitForBrowserTranslation(state.extracted.body);
        setProgress(`本文を翻訳しています（0 / ${chunks.length}）`,0,chunks.length);
        for(let i=0;i<chunks.length;i++){
          if(token!==state.generation || controller.signal.aborted)return;
          const t=await translator.translate(chunks[i],{signal:controller.signal});
          if(token!==state.generation || controller.signal.aborted)return;
          applyTranslatedChunk(i,t,i+1,chunks.length);
        }
        state.finished=true;
      }finally{translator.destroy?.();}
    }else{
      const resp=await fetch("api/translate",{
        method:"POST",headers:{"Content-Type":"application/json"},signal:controller.signal,
        body:JSON.stringify({title:state.extracted.title,body:state.extracted.body})
      });
      if(!resp.ok){const j=await resp.json().catch(()=>({}));throw new Error(j.detail||`翻訳エラー（HTTP ${resp.status}）`);}
      if(!resp.body)throw new Error("ブラウザがレスポンスのストリームに対応していません。");
      const reader=resp.body.getReader(),decoder=new TextDecoder();
      let buffer="",total=1,count=0,done=false;
      const consume=(obj)=>{
        if(token!==state.generation)return;
        switch(obj.type){
          case "start": total=obj.total||1;setProgress(`本文を翻訳しています（0 / ${total}）`,0,total);break;
          case "title": state.titleJa=obj.text;$("targetTitle").textContent=obj.text;updateButtons();break;
          case "chunk": count++;applyTranslatedChunk(obj.index,obj.text,count,total);break;
          case "complete": state.finished=true;done=true;break;
          case "error": throw new Error(obj.message||"翻訳に失敗しました。");
        }
      };
      while(true){
        const {value,done:ended}=await reader.read();if(ended)break;
        buffer+=decoder.decode(value,{stream:true});
        let index;
        while((index=buffer.indexOf("\n"))>=0){
          const line=buffer.slice(0,index);buffer=buffer.slice(index+1);
          if(line.trim())consume(JSON.parse(line));
        }
      }
      if(buffer.trim())consume(JSON.parse(buffer));
      if(!done)throw new Error("翻訳が途中で終了しました。途中までの訳文は保存できます。");
    }
    if(token===state.generation){
      processState("翻訳が完了しました","done");disableProgress();
      if(!state.titleJa)$("targetTitle").textContent="（タイトル翻訳なし）";
    }
  }catch(err){
    if(token!==state.generation)return;
    if(err.name==="AbortError" || controller.signal.aborted){
      processState("翻訳を中止しました","");disableProgress();
    }else{
      processState("翻訳を完了できませんでした","error");disableProgress();
      inform(`翻訳に失敗しました: ${err.message || String(err)}。原文の読み上げは利用できます。`);
    }
  }finally{
    if(token===state.generation){state.translating=false;updateButtons();}
  }
}
function exportedData(){
  if(!state.extracted)return null;
  return {
    file:state.filename,
    extraction_engine:state.extracted?.engine || "unknown",
    translation_provider:$("translationMode").value,
    translation_completed:state.finished,
    title:{original:state.extracted.title,japanese:state.titleJa},
    body:{original:state.extracted.body,japanese:getTranslationText()},
    blocks:state.extracted.blocks,
    extracted_characters:state.extracted.characters
  };
}
function download(filename,content,mime){
  const url=URL.createObjectURL(new Blob([content],{type:mime}));
  const a=document.createElement("a");a.href=url;a.download=filename;document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),3000);
}
function exportData(format){
  const data=exportedData();if(!data)return;
  const base=state.filename.replace(/\.pdf$/i,"").replace(/[^a-zA-Z0-9\-_.\u3040-\u30ff\u3400-\u9fff]/g,"_") || "paper";
  if(format==="json")download(`${base}_ja.json`,JSON.stringify(data,null,2),"application/json;charset=utf-8");
  else download(`${base}_ja.txt`,[
    "【原題】",data.title.original,"","【邦題】",data.title.japanese,"",
    "【原文】",data.body.original,"","【日本語訳】",data.body.japanese
  ].join("\n"),"text/plain;charset=utf-8");
}

// Web Speech API: short utterances are more reliable for long academic papers.
function segmentSpeech(text, maxChars=135){
  const result=[];
  const parts=text.split(/(?<=[。！？.!?])\s*|\n+/u).filter(Boolean);
  for(const item of parts){
    let rest=item.trim();
    while(rest.length>maxChars){
      const prefix=rest.slice(0,maxChars);
      const split=Math.max(prefix.lastIndexOf("、"),prefix.lastIndexOf(","),prefix.lastIndexOf(" "));
      const limit=split>maxChars*0.5?split+1:maxChars;
      result.push(rest.slice(0,limit).trim());rest=rest.slice(limit).trim();
    }
    if(rest)result.push(rest);
  }
  return result;
}
function syncVoices(){
  if(!("speechSynthesis" in window))return;
  state.voices=speechSynthesis.getVoices();
  const desired=$("speechSource").value==="translation"?"ja":"en";
  const prior=$("voiceSelect").value;
  const choices=state.voices.filter(v=>v.lang.toLowerCase().startsWith(desired));
  const list=choices.length?choices:state.voices;
  $("voiceSelect").replaceChildren();
  const def=document.createElement("option");def.value="";def.textContent="音声を自動選択";$("voiceSelect").append(def);
  for(const v of list){
    const o=document.createElement("option");o.value=v.voiceURI;o.textContent=`${v.name} (${v.lang})`;
    $("voiceSelect").append(o);
  }
  if(list.some(v=>v.voiceURI===prior))$("voiceSelect").value=prior;
  else if(choices.length)$("voiceSelect").value=choices[0].voiceURI;
}
function stopSpeech(){
  state.speechGeneration++;state.speaking=false;state.paused=false;state.speechSegments=[];state.speechIndex=0;
  if("speechSynthesis" in window)speechSynthesis.cancel();
  $("speechProgress").textContent="";$("playBtn").querySelector("span").textContent="再生";
  updateButtons();
}
function playSpeech(){
  if(!("speechSynthesis" in window)){inform("このブラウザは音声合成に対応していません。");return;}
  const text=getSpeechText();
  if(!text.trim()){inform("読み上げる文章がありません。");return;}
  stopSpeech();
  state.speechSegments=segmentSpeech(text);
  if(!state.speechSegments.length)return;
  const token=state.speechGeneration;
  state.speaking=true;state.speechIndex=0;state.paused=false;
  const isJapanese=$("speechSource").value==="translation";
  const lang=isJapanese?"ja-JP":"en-US";
  const voice=state.voices.find(v=>v.voiceURI===$("voiceSelect").value);
  const rate=Number($("rateSelect").value)||1;
  const speakNext=()=>{
    if(token!==state.speechGeneration || !state.speaking)return;
    if(state.speechIndex>=state.speechSegments.length){stopSpeech();return;}
    const u=new SpeechSynthesisUtterance(state.speechSegments[state.speechIndex]);
    u.lang=lang;u.rate=rate;if(voice)u.voice=voice;
    const ix=state.speechIndex;
    u.onend=()=>{
      if(token!==state.speechGeneration)return;
      state.speechIndex=ix+1;
      speakNext();
    };
    u.onerror=(e)=>{
      if(token!==state.speechGeneration)return;
      // Some engines report "interrupted" on cancellation; do not surface as a false error.
      if(e.error!=="interrupted" && e.error!=="canceled")inform(`音声再生エラー: ${e.error}`);
      stopSpeech();
    };
    $("speechProgress").textContent=`読み上げ中 ${ix+1} / ${state.speechSegments.length}`;
    speechSynthesis.speak(u);
  };
  $("playBtn").querySelector("span").textContent="最初から";
  updateButtons();speakNext();
}
function pauseSpeech(){
  if(!state.speaking)return;
  if(state.paused){speechSynthesis.resume();state.paused=false;$("pauseBtn").setAttribute("aria-label","一時停止");$("speechProgress").textContent="読み上げを再開しました";}
  else {speechSynthesis.pause();state.paused=true;$("pauseBtn").setAttribute("aria-label","再開");$("speechProgress").textContent="一時停止中";}
}
async function updateHealth(){
  try{
    const r=await fetch("api/health",{cache:"no-store"});
    const data=await r.json();
    $("extractStatus").classList.toggle("up",!!data.extraction);
    $("extractStatus").classList.toggle("down",!data.extraction);
    $("extractStatus").querySelector("b").textContent=data.extraction?"稼働中":"要確認";
    await updateTranslatorHealth(data);
  }catch{
    for(const id of ["extractStatus","translationStatus"]){
      $(id).classList.add("down");$(id).querySelector("b").textContent="要確認";
    }
  }
}
async function updateTranslatorHealth(health){
  const el=$("translationStatus"), note=$("modelNote"), mode=$("translationMode").value;
  if(mode === "libretranslate"){
    const up=Boolean(state.config?.libretranslate_configured && health.backend_translation);
    el.classList.toggle("up",up);el.classList.toggle("down",!up);
    el.querySelector("b").textContent=up?"翻訳API接続済":"API未設定・未接続";
    note.textContent="設定されたLibreTranslateに本文を送信して翻訳します。非公開PDFの送信先に注意してください。";
    return;
  }
  let status="unavailable";
  if(window.isSecureContext && "Translator" in self){
    try{status=await Translator.availability({sourceLanguage:"en",targetLanguage:"ja"});}catch{}
  }
  state.browserAvailability=status;
  const available=["available","downloadable","downloading"].includes(status);
  el.classList.toggle("up",available);el.classList.toggle("down",!available);
  const words={available:"ブラウザで利用可",downloadable:"初回ダウンロード必要",downloading:"ダウンロード中",unavailable:"利用不可"};
  el.querySelector("b").textContent=words[status]||"利用不可";
  if(!window.isSecureContext){
    note.textContent="HTTPで開いています。翻訳にはHTTPS、またはSSHトンネル経由のlocalhostでアクセスしてください。";
  }else if(status==="unavailable"){
    note.textContent="このブラウザでは内蔵翻訳を利用できません。PC版Chrome / Edgeで開くかLibreTranslateを設定してください。";
  }else if(status==="downloadable" || status==="downloading"){
    note.textContent="「日本語に翻訳する」を押すと、翻訳用の言語パックをダウンロードします（初回のみ）。";
  }else{
    note.textContent="翻訳は端末内で処理します。PDFの文章を外部の翻訳サービスに送信しません。";
  }
}
async function loadConfig(){
  try{
    state.config=await (await fetch("api/config")).json();
    $("translationMode").value=state.config.translation_provider==="libretranslate"?"libretranslate":"browser";
    const libreOption=$("translationMode").querySelector('option[value="libretranslate"]');
    if(libreOption && !state.config.libretranslate_configured){
      libreOption.textContent="LibreTranslate（サーバー側の設定が必要）";
    }
    await updateHealth();
  }catch(e){inform(`サーバー設定を取得できません: ${e.message}`);}
}
$("pdfInput").addEventListener("change",e=>{const file=e.target.files?.[0];if(file)upload(file);e.target.value="";});
const drop=$("dropzone");
drop.addEventListener("keydown",e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();$("pdfInput").click();}});
for(const name of ["dragenter","dragover"])drop.addEventListener(name,e=>{e.preventDefault();drop.classList.add("dragging");});
for(const name of ["dragleave","drop"])drop.addEventListener(name,e=>{e.preventDefault();drop.classList.remove("dragging");});
drop.addEventListener("drop",e=>{const file=e.dataTransfer?.files?.[0];if(file)upload(file);});
$("retranslateBtn").addEventListener("click",translatePaper);
$("translationMode").addEventListener("change",()=>{updateHealth();});
$("cancelBtn").addEventListener("click",()=>{state.controller?.abort();});
$("jsonBtn").addEventListener("click",()=>exportData("json"));
$("txtBtn").addEventListener("click",()=>exportData("txt"));
$("playBtn").addEventListener("click",playSpeech);
$("pauseBtn").addEventListener("click",pauseSpeech);
$("stopBtn").addEventListener("click",stopSpeech);
$("speechSource").addEventListener("change",()=>{stopSpeech();syncVoices();updateButtons();});
$("voiceSelect").addEventListener("change",()=>{if(state.speaking)stopSpeech();});
$("rateSelect").addEventListener("change",()=>{if(state.speaking)stopSpeech();});
if("speechSynthesis" in window){
  speechSynthesis.addEventListener?.("voiceschanged",syncVoices);
  syncVoices();
}else{inform("ブラウザの音声合成機能が利用できません。ChromeまたはEdgeをお試しください。","info");}
loadConfig();updateButtons();
setInterval(updateHealth,60000);
