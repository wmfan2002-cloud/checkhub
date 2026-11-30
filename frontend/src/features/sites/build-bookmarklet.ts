/** 从目标站点的浏览器存储采集登录凭据；Sub2API 使用 auth_token / auth_user。 */
export function buildBookmarklet(key: string, origin: string): string {
  return "javascript:" + [
    "(function(){",
    `var k=${JSON.stringify(key)},e=${JSON.stringify(`${origin}/api/collect`)};`,
    'var t="",u="",r=localStorage.getItem("refresh_token")||"";',
    'var ks=["auth_token","access_token","accessToken","new_api_token","new-api-token","user_token","token"];',
    'for(var i=0;i<ks.length&&!t;i++){try{var v=localStorage.getItem(ks[i]);if(v&&v.length>8&&v.indexOf("{")<0)t=v}catch(x){}}',
    'if(!t){for(var j=0;j<localStorage.length&&!t;j++){var kk=localStorage.key(j),vv=localStorage.getItem(kk);',
    'if(vv&&vv.length<5000&&(vv.indexOf("access_token")>-1||vv.indexOf("accessToken")>-1)){',
    'try{var o=JSON.parse(vv);if(o.access_token)t=o.access_token;if(!u)u=o.user_id||o.id||""}catch(x){}}}}',
    'if(!u){var uk=["auth_user","user","userInfo","user_info","new-api-user","userData"];',
    'for(var i=0;i<uk.length&&!u;i++){try{var uv=localStorage.getItem(uk[i]);if(uv){var uo=JSON.parse(uv);',
    'u=uo.id||uo.user_id||uo.user?.id||""}}catch(x){}}}',
    'if(!t){alert("未找到 token，请确认已登录");return}',
    'fetch(e,{method:"POST",headers:{"Content-Type":"application/json"},',
    'body:JSON.stringify({site_url:location.origin,access_token:t,refresh_token:r,user_id:String(u),key:k})})',
    '.then(function(r){return r.json()}).then(function(d){alert(d.success?"[OK] "+d.message:"[失败] "+(d.error||""))})',
    '.catch(function(){alert("连接采集服务失败")})})();',
  ].join("");
}
