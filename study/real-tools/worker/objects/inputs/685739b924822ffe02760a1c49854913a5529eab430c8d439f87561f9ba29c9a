package body P_Bst_Insert with SPARK_Mode is
   function Copy (Root : access constant Node) return Tree_Access is
   begin
      if Root = null then return null;
      else return new Node'(Root.Key, Copy (Root.Left), Copy (Root.Right));
      end if;
   end Copy;
   procedure Insert (Root : in out Tree_Access; Key : Integer) is
   begin
      null; -- SPARK-BI-2 / BI-2: mutant omits the required key.
   end Insert;
end P_Bst_Insert;
