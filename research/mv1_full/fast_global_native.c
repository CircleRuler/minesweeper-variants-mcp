/* Offline public C/O/S connectivity extension, no game or file access.
   Fast-local ternary clue tables are shared via the same Board ABI. */
#include "fastcore.c"
typedef struct { U all,left,right,edge; int w,type,total; } Graph;
static Graph graph(int w,int type,int total){
 Graph g; g.w=w;g.type=type;g.total=total;g.all=w==8?~(U)0:(((U)1<<(w*w))-1);
 g.left=0;for(int i=0;i<w;i++)g.left|=(U)1<<(i*w);g.right=g.left<<(w-1);
 U top=((U)1<<w)-1;g.edge=top|(top<<(w*(w-1)))|g.left|g.right;return g;}
static U adj(Graph *g,U u,int e){U h=((u&~g->left)>>1)|((u&~g->right)<<1);U v=e?(h|u):u;return (h|(v>>g->w)|(v<<g->w))&g->all;}
static U flood(Graph *g,U seed,U may,int e){U old;do{old=seed;seed|=adj(g,seed,e)&may;}while(seed!=old);return seed;}
static U group(Graph *g,U need,U may,int n,int e){
 if(!n)return 0;if(need){U v=flood(g,bit(need),may,e);return !(need&~v)&&count(v)>=n?v:0;}
 U r=0;while(may){U v=flood(g,bit(may),may,e);if(count(v)>=n)r|=v;may^=v;}return r;}
static void degree(Graph *g,U u,U *one,U *two,U *three){
 U a=(u&~g->left)>>1,b=(u&~g->right)<<1,c=u>>g->w,d=u<<g->w;
 *one=a|b|c|d;*two=(a&b)|(c&d)|((a|b)&(c|d));*three=((a&b)&(c|d))|((c&d)&(a|b));}
static U avoid_cross(Graph *g,U a,U b){int w=g->w;U r=~g->right,a1=a>>1,a2=a>>w,a3=a>>(w+1);
 return ((a&a3&(b>>1)&r)<<w)|((a&a3&(b>>w)&r)<<1)|(a1&a2&(b>>(w+1))&r)|((a1&a2&b&r)<<(w+1));}
static int graph_prop(Graph *g,U *pm,U *ps){U m=*pm,s=*ps,A=g->all;int t=g->total,n=g->w*g->w;
 if(m&s)return 0;if(g->type=='O'){
 U may=A^s,v=flood(g,may&g->edge,may,0);if(m&~v)return 0;s|=A^v;v=group(g,s,A^m,n-t,0);if((s&~v)||count(v)<n-t)return 0;m|=A^v;
 U fm=avoid_cross(g,m,s),fs=avoid_cross(g,s,m);m|=fm;s|=fs;
 }else{U v=group(g,m,A^s,t,g->type=='C');if((m&~v)||count(v)<t)return 0;s|=A^v;
 if(g->type=='S'){if(t<2)return 0;U one,two,three,can1,can2,can3;
 degree(g,m,&one,&two,&three);degree(g,A^s,&can1,&can2,&can3);s|=A&(three|~can1);
 U ends=m&~can2,pos=(A^s)&~two;int k=count(ends),j=count(pos);if(k>2||j<2)return 0;if(j==2)m|=pos;
 s|=adj(g,two&m,0)&~m;m|=adj(g,ends,0)&~s;if(k==2){degree(g,A^s,&can1,&can2,&can3);m|=adj(g,(m&~ends)&~can3,0)&~s;}
 }}if(m&s)return 0;*pm=m;*ps=s;return 1;}
API int check_graph(int w,int type,int total,U *m,U *s){Graph g=graph(w,type,total);return graph_prop(&g,m,s);}
static int gclose(Board *b,Graph *g,U *m,U *s){U old;do{old=*m|*s;if(!close_board(b,m,s)||!graph_prop(g,m,s))return 0;}while(old!=(*m|*s));return 1;}
static int gdfs(Board *b,Graph *g,U m,U s){
 if((++b->nodes&127)==0 && b->stop())return -1;if(!gclose(b,g,&m,&s))return 0;
 if(b->nodes==1){b->root_m=m;b->root_s=s;}U u=g->all&~(m|s);if(!u){b->model=m;return 1;}
 U c=0;for(int i=0;i<b->no&&!c;i++)c=b->order[i]&u;U v=bit(c?c:u);int mine=(b->phase&v)!=0;
 int r=gdfs(b,g,m|(mine?v:0),s|(mine?0:v));return r?r:gdfs(b,g,m|(mine?0:v),s|(mine?v:0));}
API int search_global(Board *b,U m,U s,int w,int type,int total){Graph g=graph(w,type,total);b->nodes=0;b->root_m=b->root_s=0;return gdfs(b,&g,m,s);}
/* Direct consequences / failed literals: safe independent of finding a witness.
   Wrapper checks deadline between calls. Returns 0 for contradiction, else 1. */
API int close_global(Board *b,U *m,U *s,int w,int type,int total){Graph g=graph(w,type,total);return gclose(b,&g,m,s);}
