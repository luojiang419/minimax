// 独立 Worker 推理，可通过 terminate 立即取消，避免阻塞编辑界面。
let session,ort;
self.onmessage=async({data})=>{
  try{
    if(data.type==='init'){
      ort=await import(data.vendor+'ort.wasm.min.mjs');ort.env.wasm.numThreads=1;
      ort.env.wasm.wasmPaths={mjs:data.vendor+'ort-wasm-simd-threaded.mjs'};ort.env.wasm.wasmBinary=data.wasm;
      session=await ort.InferenceSession.create(data.model,{executionProviders:['wasm'],graphOptimizationLevel:'all'});
      self.postMessage({id:data.id,inputs:session.inputNames,outputs:session.outputNames});
    }else if(data.type==='predict'){
      if(!session)throw new Error('精准模型未初始化');
      const tensor=new ort.Tensor('float32',Float32Array.from(data.frames),[1,100,27,48,3]);
      const result=await session.run({[session.inputNames[0]]:tensor});
      const single=Float32Array.from(result[session.outputNames[0]].data),many=Float32Array.from(result[session.outputNames[1]].data);
      for(const output of Object.values(result))output.dispose?.();tensor.dispose?.();
      self.postMessage({id:data.id,single,many},[single.buffer,many.buffer]);
    }
  }catch(error){self.postMessage({id:data.id,error:`TransNet V2：${error.message||error}`});}
};
