const acorn=require("acorn"),fs=require("fs"),crypto=require("crypto"),idx=[]
for(const file of process.argv.slice(2)){
 const raw=fs.readFileSync(file,"utf8")
 const scripts=file.endsWith(".html")?[...raw.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m=>[m[1],m.index+8]):[[raw,0]]
 for(const [src,offset] of scripts){
  const tree=acorn.parse(src,{ecmaVersion:"latest",sourceType:"script"})
  const walk=(n,par)=>{
   if(!n||typeof n!=="object")return
   if(["FunctionDeclaration","FunctionExpression","ArrowFunctionExpression"].includes(n.type)){
    let name=n.id?.name||par.id?.name||(par.left&&src.slice(par.left.start,par.left.end))||"<callback>"
    const digest=crypto.createHash("sha256").update(src.slice(n.start,n.end)).digest("hex").slice(0,16)
    idx.push([file,name,offset+n.start,offset+n.end,digest])
   }
   for(const v of Object.values(n))if(typeof v==="object")walk(v,n)
  }
  walk(tree,null)
 }
}
console.log(JSON.stringify(idx))