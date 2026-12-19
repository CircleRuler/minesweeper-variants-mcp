/* Offline public Boolean CSP kernel. No file, clock, allocation or game APIs. */
typedef unsigned long long U;
#if defined(_WIN32)
#define API __declspec(dllexport)
#else
#define API __attribute__((visibility("default")))
#endif
typedef struct { U mask; const int *tab; const U *expand; } Table;
typedef struct { U ray[4][9]; int len[4], target, signed_y; } Eye; /* ray[d][j]: prefix of length j */
typedef struct { U pos, neg; } Clause;
typedef struct { U mask; int count; } Count;
typedef struct { U starts; int stride,n,mode; } Line; /* modes: 0 not all mine, 1 not all safe, 2 triple coverage */
typedef int (*Stop)(void);
typedef struct { U all,phase; const Table *tables; const Eye *eyes; const Clause *clauses; const Count *counts; const Line *lines; const U *order; int nt,ne,nc,nk,nl,no,cover,bmi2; Stop stop; U nodes,model,root_m,root_s; } Board;
static U bit(U x){return x & -x;}
static int count(U x){return __builtin_popcountll(x);}
static int table_build(int *t,const unsigned char *allowed,int n,int i,int idx,int pw,int m,int s){
 if(i==n){ return t[idx]=allowed[m]?(m|(s<<8)):-1; }
 int a=table_build(t,allowed,n,i+1,idx+pw,pw*3,m|(1<<i),s);
 int b=table_build(t,allowed,n,i+1,idx+2*pw,pw*3,m,s|(1<<i));
 /* Descendants with a wildcard at position i were not visited. Generate
    all later ternary assignments by merging precomputed child values. */
 int end=1;for(int j=i+1;j<n;j++)end*=3;
 for(int j=0;j<end;j++){int k=idx+3*pw*j;int x=t[k+pw],y=t[k+2*pw];t[k]=x<0?y:y<0?x:x&y;}
 (void)a;(void)b;return t[idx];
}
API void make_table(int *t,const unsigned char *allowed,int n){table_build(t,allowed,n,0,0,1,0,0);}
static const int tern[256]={0,1,3,4,9,10,12,13,27,28,30,31,36,37,39,40,81,82,84,85,90,91,93,94,108,109,111,112,117,118,120,121,243,244,246,247,252,253,255,256,270,271,273,274,279,280,282,283,324,325,327,328,333,334,336,337,351,352,354,355,360,361,363,364,729,730,732,733,738,739,741,742,756,757,759,760,765,766,768,769,810,811,813,814,819,820,822,823,837,838,840,841,846,847,849,850,972,973,975,976,981,982,984,985,999,1000,1002,1003,1008,1009,1011,1012,1053,1054,1056,1057,1062,1063,1065,1066,1080,1081,1083,1084,1089,1090,1092,1093,2187,2188,2190,2191,2196,2197,2199,2200,2214,2215,2217,2218,2223,2224,2226,2227,2268,2269,2271,2272,2277,2278,2280,2281,2295,2296,2298,2299,2304,2305,2307,2308,2430,2431,2433,2434,2439,2440,2442,2443,2457,2458,2460,2461,2466,2467,2469,2470,2511,2512,2514,2515,2520,2521,2523,2524,2538,2539,2541,2542,2547,2548,2550,2551,2916,2917,2919,2920,2925,2926,2928,2929,2943,2944,2946,2947,2952,2953,2955,2956,2997,2998,3000,3001,3006,3007,3009,3010,3024,3025,3027,3028,3033,3034,3036,3037,3159,3160,3162,3163,3168,3169,3171,3172,3186,3187,3189,3190,3195,3196,3198,3199,3240,3241,3243,3244,3249,3250,3252,3253,3267,3268,3270,3271,3276,3277,3279,3280};
#if defined(__x86_64__) && (defined(__clang__) || defined(__GNUC__))
__attribute__((target("bmi2"))) static int extract2(U v,U mask){return (int)__builtin_ia32_pext_di(v,mask);}
API int has_bmi2(void){unsigned a=7,b,c=0,d;__asm__("cpuid":"+a"(a),"=b"(b),"+c"(c),"=d"(d));return (b>>8)&1;}
#else
#define extract2 extract
API int has_bmi2(void){return 0;}
#endif
static int extract(U v,U mask){int k=1,r=0;while(mask){U b=bit(mask);if(b&v)r+=k;k*=2;mask-=b;}return r;}
static int close_board(Board *b,U *pm,U *ps){U m=*pm,s=*ps,old,cover; do {
 if(m&s)return 0;old=m|s;cover=0;
 for(int i=0;i<b->nk;i++){Count c=b->counts[i];U u=c.mask&~(m|s);int left=c.count-count(c.mask&m),n=count(u);if(left<0||left>n)return 0;if(left==0)s|=u;else if(left==n)m|=u;}
 for(int i=0;i<b->nc;i++){Clause c=b->clauses[i];if((c.pos&m)|(c.neg&s))continue;U u=(c.pos&~s)|(c.neg&~m);if(!u)return 0;if(!(u&(u-1))){m|=u&c.pos;s|=u&c.neg;}}
 for(int i=0;i<b->nl;i++){Line l=b->lines[i];int d=l.stride;U t=l.mode==0?m:l.mode==1?s:~s;
 U a=t&(t>>d);if(l.n>=3)a&=t>>(2*d);if(l.n==5)a&=(t>>(3*d))&(t>>(4*d));
 if(l.mode==2){a&=l.starts;cover|=a|(a<<d)|(a<<(2*d));continue;}
 if(a&l.starts)return 0;U f=0;for(int k=0;k<l.n;k++){U z=l.starts;for(int j=0;j<l.n;j++)if(j!=k)z&=t>>(j*d);f|=z<<(k*d);}if(l.mode==0)s|=f;else m|=f;}
 if(b->cover)s|=b->all&~cover;
 for(int i=0;i<b->nt;i++){Table t=b->tables[i];int x,y;if(b->bmi2){x=extract2(m,t.mask);y=extract2(s,t.mask);}else{x=extract(m,t.mask);y=extract(s,t.mask);}if(x&y)return 0;int r=t.tab[tern[x]+2*tern[y]];if(r<0)return 0;m|=t.expand[r&255];s|=t.expand[r>>8];}
 for(int i=0;i<b->ne;i++){const Eye *e=&b->eyes[i];int lo[4],hi[4],allowed[4],L=0,H=0;
  for(int d=0;d<4;d++){lo[d]=999;hi[d]=-999;allowed[d]=0;int sign=e->signed_y&&d>=2?-1:1;for(int j=0;j<=e->len[d];j++){U pre=e->ray[d][j],end=j<e->len[d]?pre^e->ray[d][j+1]:0;if(pre&m)break;if(end&s)continue;allowed[d]|=1<<j;int n=sign*j;if(n<lo[d])lo[d]=n;if(n>hi[d])hi[d]=n;}if(!allowed[d])return 0;L+=lo[d];H+=hi[d];}
  int target=e->target;if(target<L||target>H)return 0;for(int d=0;d<4;d++){int sign=e->signed_y&&d>=2?-1:1;U pmine=~(U)0,psafe=~(U)0;int any=0;for(int j=0;j<=e->len[d];j++)if((allowed[d]>>j)&1){int rem=target-sign*j;if(rem<L-lo[d]||rem>H-hi[d])continue;U pre=e->ray[d][j],end=j<e->len[d]?pre^e->ray[d][j+1]:0;pmine&=end;psafe&=pre;any=1;}if(!any)return 0;m|=pmine;s|=psafe;}}
 }while((m|s)!=old);if(m&s)return 0;*pm=m;*ps=s;return 1;}
static int dfs(Board *b,U m,U s){if((++b->nodes&127)==0 && b->stop())return -1;if(!close_board(b,&m,&s))return 0;
 if(b->nodes==1){b->root_m=m;b->root_s=s;}U u=b->all&~(m|s);if(!u){b->model=m;return 1;}U x=0;for(int i=0;i<b->no&&!x;i++)x=b->order[i]&u;x=bit(x?x:u);int mine=(b->phase&x)!=0;
 int r=dfs(b,m|(mine?x:0),s|(mine?0:x));return r?r:dfs(b,m|(mine?0:x),s|(mine?x:0));}
API int search(Board *b,U m,U s){b->nodes=0;b->root_m=b->root_s=0;return dfs(b,m,s);}
