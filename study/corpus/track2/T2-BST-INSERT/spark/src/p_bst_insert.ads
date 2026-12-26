pragma Unevaluated_Use_Of_Old (Allow);
package P_Bst_Insert with SPARK_Mode is
   type Node;
   type Tree_Access is access Node;
   type Node is record
      Key   : Integer;
      Left  : Tree_Access;
      Right : Tree_Access;
   end record;

   function Contains
     (Root : access constant Node; Query : Integer) return Boolean is
     (Root /= null
      and then (Query = Root.Key
                or else Contains (Root.Left, Query)
                or else Contains (Root.Right, Query)))
     with Subprogram_Variant => (Structural => Root);

   function All_Less
     (Root : access constant Node; Bound : Integer) return Boolean is
     (Root = null
      or else (Root.Key < Bound
               and then All_Less (Root.Left, Bound)
               and then All_Less (Root.Right, Bound)))
     with Subprogram_Variant => (Structural => Root);

   function All_Greater
     (Root : access constant Node; Bound : Integer) return Boolean is
     (Root = null
      or else (Bound < Root.Key
               and then All_Greater (Root.Left, Bound)
               and then All_Greater (Root.Right, Bound)))
     with Subprogram_Variant => (Structural => Root);

   function Is_BST (Root : access constant Node) return Boolean is
     (Root = null
      or else (Is_BST (Root.Left)
               and then Is_BST (Root.Right)
               and then All_Less (Root.Left, Root.Key)
               and then All_Greater (Root.Right, Root.Key)))
     with Subprogram_Variant => (Structural => Root);

   function Copy (Root : access constant Node) return Tree_Access
     with Ghost,
          Subprogram_Variant => (Structural => Root),
          Post => Is_BST (Copy'Result) = Is_BST (Root)
            and then
              (for all Query in Integer =>
                 Contains (Copy'Result, Query) = Contains (Root, Query));

   procedure Insert (Root : in out Tree_Access; Key : Integer)
     with Pre => Is_BST (Root), -- SPARK-BI-1 / BI-1
          Post => Is_BST (Root) -- SPARK-BI-3 / BI-3
            and then
              (for all Query in Integer =>
                 Contains (Root, Query) =
                   (Contains (Copy (Root)'Old, Query) or else Query = Key)); -- SPARK-BI-2 / BI-2
   -- SPARK-BI-4 / BI-4 is recursive descent through one owned child.
end P_Bst_Insert;
